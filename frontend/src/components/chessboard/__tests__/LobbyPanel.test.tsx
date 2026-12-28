// The "Lobby / Live" tab (LobbyPanel): empty states, rows of challenges and of games in progress, the casual
// game badge, what a rated challenge would give (task 53.13), blocking buttons during one's own game, switching tabs,
// the filter by game type (chips, counters, the "show all" reset, remembering the choice). The arena announcement is a
// fetch stub.

import {cleanup, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {LobbyPanel} from '../LobbyPanel';
import type {LobbyPanelProps} from '../LobbyPanel';
import {makeI18n} from '../../../i18n';
import {answerPresence, forgetPresence} from '../../../test/presence';

const {t} = makeI18n('en');

beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ok: true, status: 200, json: async () => ({arena: null}), headers: new Headers()}) as Response));
});
afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
});

function setup(over: Partial<LobbyPanelProps> = {}) {
    const props: LobbyPanelProps = {
        lobbyTab: 'lobby', onLobbyTabChange: vi.fn(), queuePlayers: [], liveGames: [], isSearching: false,
        gameId: null, gameOverResult: null, onAcceptChallenge: vi.fn(), onSpectateGame: vi.fn(), ...over,
    };
    render(<MemoryRouter><LobbyPanel {...props}/></MemoryRouter>);
    return props;
}

const CHALLENGE = {user_id: 5, ticket: 't5', username: 'Anna', rating: 1500, base_time_ms: 180000, increment_ms: 2000,
    category: 'blitz'} as const;
const LIVE = {game_id: 9, white_username: 'Whitey', white_rating: 1, black_username: '', black_rating: 2,
    base_time_ms: 300000, increment_ms: 0, spectators_count: 3, is_rated: false, category: 'blitz'} as const;

describe('LobbyPanel', () => {
    it("the player's own challenge comes first, marked, counted, without Accept, and the filter does not hide it", () => {
        localStorage.setItem('regence_lobby_filter', JSON.stringify({category: 'bullet', rated: 'all'}));
        const own = {user_id: 1, ticket: 't1', username: 'Me', rating: 1400, base_time_ms: 300000, increment_ms: 3000,
            category: 'blitz', rated: false} as const;
        setup({ownEntry: own, isSearching: true, queuePlayers: [CHALLENGE]});
        const row = screen.getByTestId('lobby-own-challenge');
        expect(row).toHaveTextContent(t('lobby.ownChallenge'));
        expect(row).toHaveTextContent(`Me (${t('lobby.you')})`);
        expect(row).toHaveTextContent(t('lobby.casualBadge'));
        expect(row.querySelector('button')).toBeNull();
        // Anna's blitz challenge is filtered out (bullet only); the own one stays and is the only one counted.
        expect(screen.getByRole('button', {name: new RegExp(t('lobby.challenges'))})).toHaveTextContent(/1$/);
    });

    it("a rated challenge shows the server's stakes compactly, in words for the title and screen readers", () => {
        setup({queuePlayers: [
            {...CHALLENGE, rated: true, stakes: {win: 15, draw: 5, loss: -5}},
            {...CHALLENGE, user_id: 6, ticket: 't6', username: 'Bob', rated: true, stakes: {win: 5, draw: -5, loss: -15}},
            {...CHALLENGE, user_id: 7, ticket: 't7', username: 'Cleo', rated: false},
        ]});
        const [anna, bob] = screen.getAllByTestId('lobby-stakes');
        expect(screen.getAllByTestId('lobby-stakes')).toHaveLength(2);    // none on the friendly game
        const words = t('lobby.stakes', {win: '+15', draw: '+5', loss: '-5'});
        expect(anna).toHaveAttribute('title', words);
        expect(anna.querySelector('[aria-hidden="true"]')).toHaveTextContent(/^\+15\/\+5\/-5$/);
        expect(anna.querySelector('.sr-only')).toHaveTextContent(words);
        expect(bob.querySelector('[aria-hidden="true"]')).toHaveTextContent(/^\+5\/-5\/-15$/);
        // An even draw is plain 0, and the row keeps the challenge line beside the stakes.
        cleanup();
        setup({queuePlayers: [{...CHALLENGE, rated: true, stakes: {win: 10, draw: 0, loss: -10}}]});
        expect(screen.getByTestId('lobby-stakes').querySelector('[aria-hidden="true"]'))
            .toHaveTextContent(/^\+10\/0\/-10$/);
        expect(screen.getByTestId('lobby-stakes').parentElement).toHaveTextContent('Rating: 1500 • 3+2');
    });

    it('an empty lobby shows a hint', () => {
        setup();
        expect(screen.getByText(t('lobby.empty'))).toBeInTheDocument();
    });

    it('an empty lobby while searching shows waiting', () => {
        setup({isSearching: true});
        expect(screen.getByText(t('lobby.waiting'))).toBeInTheDocument();
    });

    it('a challenge: accept, the casual badge and a nameless player', () => {
        const props = setup({queuePlayers: [CHALLENGE, {...CHALLENGE, user_id: 6, ticket: 't6', username: '', rated: false}]});
        expect(screen.getByText('Anna')).toBeInTheDocument();
        expect(screen.getByText(t('lobby.unknownPlayer'))).toBeInTheDocument();
        expect(screen.getAllByText(t('lobby.casualBadge'))).toHaveLength(1);
        fireEvent.click(screen.getAllByRole('button', {name: new RegExp(t('lobby.accept'))})[0]);
        expect(props.onAcceptChallenge).toHaveBeenCalledWith('t5');   // by the ticket (task 39.214a)
    });

    it('a provisional rating carries "?"; a hidden child\'s rating is "?" alone (task 46.6)', () => {
        setup({queuePlayers: [{...CHALLENGE, rating: 1200, provisional: true},
            {...CHALLENGE, user_id: 7, ticket: 't7', username: null, hidden: true, rating: null, provisional: null}]});
        expect(screen.getByText(/Rating: 1200\? •/)).toBeInTheDocument();
        expect(screen.getByText(/Rating: \? •/)).toBeInTheDocument();
    });

    it('an own game in progress blocks accepting a challenge', () => {
        setup({queuePlayers: [CHALLENGE], gameId: 3});
        expect(screen.getByRole('button', {name: new RegExp(t('lobby.accept'))})).toBeDisabled();
    });

    it('after the game ends a challenge can be accepted', () => {
        setup({queuePlayers: [CHALLENGE], gameId: 3, gameOverResult: '1-0'});
        expect(screen.getByRole('button', {name: new RegExp(t('lobby.accept'))})).toBeEnabled();
    });

    it('the Live tab: a game row, watching and returning to challenges', () => {
        const props = setup({lobbyTab: 'live', liveGames: [LIVE]});
        expect(screen.getByText(t('common.black'))).toBeInTheDocument();
        expect(screen.getByText(t('lobby.casualBadge'))).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', {name: new RegExp(t('lobby.watch'))}));
        expect(props.onSpectateGame).toHaveBeenCalledWith(9);
        fireEvent.click(screen.getByRole('button', {name: new RegExp(t('lobby.challenges'))}));
        expect(props.onLobbyTabChange).toHaveBeenCalledWith('lobby');
    });

    it('the Live tab without games and switching to it', () => {
        const props = setup({lobbyTab: 'live'});
        expect(screen.getByText(t('lobby.noLiveGames'))).toBeInTheDocument();
        fireEvent.click(screen.getAllByRole('button')[1]);
        expect(props.onLobbyTabChange).toHaveBeenCalledWith('live');
    });

    it('the Live tab leads to the games against bots on the Watch page (owner, 11.12.2026)', () => {
        setup({lobbyTab: 'live'});
        expect(screen.getByTestId('lobby-bot-games-link')).toHaveAttribute('href', '/watch');
        cleanup();
        setup({lobbyTab: 'lobby'});
        expect(screen.queryByTestId('lobby-bot-games-link')).toBeNull();
    });

    it('during an own game in progress watching is unavailable', () => {
        setup({lobbyTab: 'live', liveGames: [LIVE], gameId: 3});
        expect(screen.getByRole('button', {name: new RegExp(t('lobby.watch'))})).toBeDisabled();
    });

    it('the category filter narrows the list and the counter', () => {
        const bullet = {...CHALLENGE, user_id: 7, ticket: 't7', username: 'Boris', category: 'bullet'} as const;
        setup({queuePlayers: [CHALLENGE, bullet]});
        fireEvent.click(screen.getByRole('button', {name: t('ratingCategory.bullet')}));
        expect(screen.queryByText('Anna')).not.toBeInTheDocument();
        expect(screen.getByText('Boris')).toBeInTheDocument();
        expect(screen.getByRole('button', {name: new RegExp(t('lobby.challenges'))})).toHaveTextContent('1');
    });

    it('when the filter hides everything, "show all" brings the rows back', () => {
        setup({lobbyTab: 'live', liveGames: [LIVE]});
        fireEvent.click(screen.getByRole('button', {name: t('lobby.filterRated.rated')}));
        expect(screen.getByText(t('lobby.filteredOut'))).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', {name: t('lobby.filterReset')}));
        expect(screen.getByRole('button', {name: new RegExp(t('lobby.watch'))})).toBeInTheDocument();
    });

    it('the chosen filter is remembered for the next visit', () => {
        const first = render(<MemoryRouter><LobbyPanel {...{
            lobbyTab: 'lobby', onLobbyTabChange: vi.fn(), queuePlayers: [CHALLENGE], liveGames: [], isSearching: false,
            gameId: null, gameOverResult: null, onAcceptChallenge: vi.fn(), onSpectateGame: vi.fn(),
        }}/></MemoryRouter>);
        fireEvent.click(screen.getByRole('button', {name: t('lobby.filterRated.casual')}));
        first.unmount();
        setup({queuePlayers: [CHALLENGE]});
        expect(screen.getByRole('button', {name: t('lobby.filterRated.casual')})).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByText(t('lobby.filteredOut'))).toBeInTheDocument();
    });
});

describe('LobbyPanel: status dots (task 44.1)', () => {
    afterEach(forgetPresence);

    it('a challenger carries the status dot - a stale challenge shows the grey ring; a hidden child has none', async () => {
        answerPresence({anna: 'offline'});
        setup({queuePlayers: [CHALLENGE, {...CHALLENGE, user_id: 6, ticket: 't6', username: null, hidden: true}]});
        const dot = await screen.findByTestId('presence-dot');
        expect(dot).toHaveAttribute('data-status', 'offline');
        expect(screen.getByText('Anna')).toContainElement(dot);
        expect(screen.getByText(t('common.hiddenPlayer'))).toBeInTheDocument();
        expect(screen.getAllByTestId('presence-dot')).toHaveLength(1);
    });

    it('the person of a live game carries the status dot, the bot side none', async () => {
        answerPresence({whitey: ['playing', 9], queenbot: 'online'});
        setup({lobbyTab: 'live', liveGames: [{...LIVE, black_username: 'QueenBot', black_bot: true}]});
        const dot = await screen.findByTestId('presence-dot');
        expect(dot).toHaveAttribute('data-status', 'playing');
        expect(screen.getByText('Whitey')).toContainElement(dot);
        expect(screen.getAllByTestId('presence-dot')).toHaveLength(1);
    });
});
