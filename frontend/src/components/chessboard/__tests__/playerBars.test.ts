// The pure rules of the player bars (chessboard/playerBars.ts, task 48.13 step 107): each rule a bar of one colour
// follows, checked alone.
import {describe, expect, it} from 'vitest';
import {barSides, playerBarProps, type PlayerBarState} from '../playerBars';
import type {HistoricalBotProfile} from '../../../config/champions';

const bot = {id: 'morphy'} as unknown as HistoricalBotProfile;
const state = (over: Partial<PlayerBarState> = {}): PlayerBarState => ({
    boardWidthPx: 480, isResizing: false, myColor: 'white', botProfile: bot, showGameInfo: true,
    players: {white: {username: 'me', rating: '1500'}, black: {username: 'rival', rating: '1600'}},
    placeOf: (name) => (name === 'rival' ? 3 : null), isLivePvp: true, berserk: {white: false, black: true},
    ratingReported: true, ratingDelta: {white: 8, black: -8}, showCaptured: true,
    captured: {white: ['p'], black: ['n', 'p']}, advantage: {white: 0, black: 2}, clocks: {white: 60_000, black: 50_000},
    inCorrespondence: false, clockRunning: true, turn: 'black', ...over,
});

describe('playerBarProps', () => {
    it('gives each colour its own player, place, rating change, captures, advantage and clock', () => {
        expect(playerBarProps('black', state())).toEqual({
            boardWidthPx: 480, isResizing: false, botProfile: bot, isWhiteSide: false, showGameInfo: true,
            playerInfo: {username: 'rival', rating: '1600'}, arenaPlace: 3, berserk: true, hasRatingInfo: true,
            ratingDelta: -8, capturedSymbols: ['n', 'p'], advantage: 2, timeMs: 50_000, clock: true, running: true,
        });
    });

    it('puts the bot profile only on the opponent side', () => {
        expect(playerBarProps('white', state()).botProfile).toBeNull();
        expect(playerBarProps('black', state({myColor: 'black'})).botProfile).toBeNull();
        expect(playerBarProps('white', state({myColor: 'black'})).botProfile).toBe(bot);
    });

    it('shows berserk only in a game between people', () => {
        expect(playerBarProps('black', state({isLivePvp: false})).berserk).toBe(false);
    });

    it('shows no captures for a game from a custom position', () => {
        expect(playerBarProps('black', state({showCaptured: false})).capturedSymbols).toEqual([]);
    });

    it('runs the clock only on the side to move, and has none in correspondence', () => {
        expect(playerBarProps('white', state()).running).toBe(false);
        expect(playerBarProps('black', state({clockRunning: false})).running).toBe(false);
        expect(playerBarProps('black', state({inCorrespondence: true})).clock).toBe(false);
    });
});

describe('barSides', () => {
    it('names the top bar by its colour and the bottom one as the player', () => {
        expect(barSides(false)).toEqual({top: 'black', bottom: 'white', topIdleKey: 'board.idleBlack', bottomIdleKey: 'board.youWhite'});
        expect(barSides(true)).toEqual({top: 'white', bottom: 'black', topIdleKey: 'board.idleWhite', bottomIdleKey: 'board.youBlack'});
    });
});
