// Moderation (task 17.4): a report from a profile, a report on a chat message, the moderator queue, an appeal.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setToken} from '../../../services/authToken';
import {ModerationPage, ReportButton} from '../ModerationPage';
import {GameChatPanel} from '../../chessboard/GameChatPanel';

function stub(handler: (url: string, init?: RequestInit) => unknown) {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => ({ok: true, status: 200, json: async () => handler(String(url), init)} as Response));
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

const posts = (fetchMock: ReturnType<typeof stub>) =>
    (fetchMock.mock.calls as unknown as [string, RequestInit][]).filter(([, init]) => init?.method === 'POST');

beforeEach(() => setToken('jwt'));
afterEach(() => {
    setToken(null);
    vi.unstubAllGlobals();
});

const SUMMARY = {
    days: 30, opened: 7, resolved: 4, open_now: 3, oldest_open_hours: 52, cheaters: 2,
    by_kind: {player: 5, cheat_review: 2}, by_action: {warn: 3, dismiss: 1}, top_targets: [{username: 'troll', reports: 4}],
};

describe('moderation', () => {
    it('a report on a player from the profile', async () => {
        const fetchMock = stub(() => ({id: 1}));
        render(<ReportButton username="troll"/>);
        fireEvent.click(screen.getByTestId('report-open'));
        fireEvent.change(screen.getByTestId('report-reason'), {target: {value: 'cheating'}});
        await act(async () => fireEvent.submit(screen.getByTestId('report-form')));
        expect(JSON.parse(String(posts(fetchMock)[0][1].body))).toMatchObject({target: 'troll', kind: 'player', reason: 'cheating'});
        expect(screen.getByTestId('report-sent')).toBeInTheDocument();
    });

    it('a report on an opponent\'s message in the game chat — with a copy of the text; there is no button for one\'s own messages', async () => {
        const fetchMock = stub(() => ({id: 2}));
        render(<GameChatPanel messages={[{sender: 'troll', text: 'you are weak', timestamp: 1}, {sender: 'me', text: 'calm down', timestamp: 2}]} chatInput=""
                              onChatInputChange={vi.fn()} onSendMessage={vi.fn()} onSendPreset={vi.fn()} isSpectator={false}
                              onLeaveSpectate={vi.fn()} myName="me" gameId={77}/>);
        expect(screen.queryByTestId('report-message-1')).toBeNull();
        await act(async () => fireEvent.click(screen.getByTestId('report-message-0')));
        expect(JSON.parse(String(posts(fetchMock)[0][1].body))).toEqual({
            target: 'troll', kind: 'message', reason: 'abuse', message_text: 'you are weak', game_id: 77,
        });
        expect(screen.getByText('Report sent')).toBeInTheDocument();
    });

    it('a chat quote the server never saw is marked "not verified" (task 39.14)', async () => {
        const item = {id: 6, kind: 'message', reason: 'abuse', comment: null, message_text: 'invented insult', message_verified: false,
            game_id: 77, created_at: null, reporter: 'me', target: 'troll', target_is_cheater: false, target_trust: 100, reports_on_target: 1};
        stub((url) => (url.endsWith('/me') ? {is_moderator: true, is_cheater: false, open_appeal: false, chat_banned_until: null}
            : url.endsWith('/queue') ? {reports: [item]} : url.endsWith('/summary') ? SUMMARY : {}));
        render(<MemoryRouter><ModerationPage/></MemoryRouter>);
        expect(await screen.findByTestId('mod-unverified-6')).toHaveTextContent('Not verified');
    });

    it('the queue heading counts every open request, not only the page listed (task 39.93)', async () => {
        const item = {id: 6, kind: 'player', reason: 'abuse', comment: null, message_text: null, message_verified: null,
            game_id: null, created_at: null, reporter: 'me', target: 'troll', target_is_cheater: false, target_trust: 100, reports_on_target: 1};
        stub((url) => (url.endsWith('/me') ? {is_moderator: true, is_cheater: false, open_appeal: false, chat_banned_until: null}
            : url.endsWith('/queue') ? {reports: [item], total: 250} : url.endsWith('/summary') ? SUMMARY : {}));
        render(<MemoryRouter><ModerationPage/></MemoryRouter>);
        expect(await screen.findByText('Queue: 250')).toBeInTheDocument();
        expect(screen.getByTestId('mod-queue-shown')).toHaveTextContent('Showing the oldest 1');
    });

    it('the moderator queue and the decision', async () => {
        const item = {id: 5, kind: 'message', reason: 'abuse', comment: null, message_text: 'you are weak', game_id: 77, created_at: null,
            reporter: 'me', target: 'troll', target_is_cheater: false, target_trust: 100, reports_on_target: 3};
        const fetchMock = stub((url) => (url.endsWith('/me') ? {is_moderator: true, is_cheater: false, open_appeal: false, chat_banned_until: null}
            : url.endsWith('/queue') ? {reports: [item]} : url.endsWith('/summary') ? SUMMARY : {id: 5, action: 'chat_ban'}));
        render(<MemoryRouter><ModerationPage/></MemoryRouter>);
        expect(await screen.findByTestId('mod-item-5')).toHaveTextContent('you are weak');
        expect(screen.getByTestId('mod-item-5')).toHaveTextContent('reports on the player: 3');
        expect(screen.queryByTestId('mod-unverified-5')).toBeNull();   // no check result - no warning
        expect(screen.queryByTestId('act-5-mark_cheater')).toBeNull();   // for a message — no cheating flag
        await act(async () => fireEvent.click(screen.getByTestId('act-5-chat_ban')));
        expect(posts(fetchMock)[0][0]).toContain('/reports/5/resolve');
    });

    it('the cheating flag is a decision with a reason; the log shows it and reloads after the decision (task 35.5)', async () => {
        const review = {id: 8, kind: 'cheat_review', reason: 'auto', comment: null, message_text: null, game_id: 31, created_at: null,
            reporter: null, target: 'suspect', target_is_cheater: false, target_trust: 12, reports_on_target: 0};
        const entry = {id: 1, report_id: 8, action: 'mark_cheater', note: 'engine rhythm in 5 games', moderator: 'mod',
            target: 'suspect', created_at: '2026-12-01T19:00:00+00:00'};
        let decided = false;
        const fetchMock = stub((url, init) => {
            if (init?.method === 'POST') { decided = true; return {id: 8, action: 'mark_cheater'}; }
            if (url.endsWith('/me')) return {is_moderator: true, is_cheater: false, open_appeal: false, chat_banned_until: null};
            if (url.endsWith('/queue')) return {reports: decided ? [] : [review]};
            if (url.endsWith('/log')) return {entries: decided ? [entry] : []};
            return SUMMARY;
        });
        render(<MemoryRouter><ModerationPage/></MemoryRouter>);
        expect(await screen.findByTestId('moderation-log')).toHaveTextContent('No decisions yet.');
        fireEvent.change(screen.getByTestId('mod-note-8'), {target: {value: 'engine rhythm in 5 games'}});
        await act(async () => fireEvent.click(screen.getByTestId('act-8-mark_cheater')));
        const [url, init] = posts(fetchMock)[0];
        expect(url).toContain('/reports/8/resolve');
        expect(JSON.parse(String(init.body))).toEqual({action: 'mark_cheater', note: 'engine rhythm in 5 games'});
        expect(await screen.findByTestId('log-note-1')).toHaveTextContent('engine rhythm in 5 games');
        expect(screen.getByTestId('log-1')).toHaveTextContent('suspect');
        expect(screen.getByTestId('log-1')).toHaveTextContent('by mod');
    });

    it("the owner's script action shows in the log as the owner's (gate G-9)", async () => {
        const owner = {id: 3, report_id: null, action: 'reset_2fa', note: 'owner: reset_two_factor.py', moderator: null,
            by_owner: true, target: 'locked_out', created_at: '2026-12-05T06:00:00+00:00'};
        stub((url) => (url.endsWith('/me') ? {is_moderator: true, is_cheater: false, open_appeal: false, chat_banned_until: null}
            : url.endsWith('/queue') ? {reports: []} : url.endsWith('/log') ? {entries: [owner]} : SUMMARY));
        render(<MemoryRouter><ModerationPage/></MemoryRouter>);
        const row = await screen.findByTestId('log-3');
        expect(row).toHaveTextContent('Two-step sign-in reset');
        expect(row).toHaveTextContent('by the site owner');
        expect(row).not.toHaveTextContent('deleted account');
    });

    it('violations summary: totals, breakdown by kind and decision, the most frequent reports', async () => {
        stub((url) => (url.endsWith('/me') ? {is_moderator: true, is_cheater: false, open_appeal: false, chat_banned_until: null}
            : url.endsWith('/queue') ? {reports: []} : SUMMARY));
        render(<MemoryRouter><ModerationPage/></MemoryRouter>);
        expect(await screen.findByTestId('summary-totals')).toHaveTextContent('Reports received: 7, resolved: 4, open now: 3');
        expect(screen.getByTestId('violations-summary')).toHaveTextContent('Oldest open report: 52 h');
        expect(screen.getByTestId('summary-kinds')).toHaveTextContent('Player report: 5');
        expect(screen.getByTestId('summary-actions')).toHaveTextContent('Warn: 3');
        expect(screen.getByTestId('summary-top')).toHaveTextContent('troll (4)');
    });

    it('an appeal for a flagged player', async () => {
        const fetchMock = stub((url) => (url.endsWith('/me') ? {is_moderator: false, is_cheater: true, open_appeal: false, chat_banned_until: null} : {id: 9}));
        render(<MemoryRouter><ModerationPage/></MemoryRouter>);
        fireEvent.change(await screen.findByTestId('appeal-text'), {target: {value: 'played myself'}});
        await act(async () => fireEvent.click(screen.getByRole('button', {name: 'File an appeal'})));
        expect(JSON.parse(String(posts(fetchMock)[0][1].body))).toEqual({comment: 'played myself'});
    });

    it('a two-step setup the owner has not endorsed: a notice and no queue (task 39.1)', async () => {
        stub((url) => (url.endsWith('/me')
            ? {is_moderator: false, moderator_needs_two_factor: false, moderator_needs_appointment: true,
                is_cheater: false, open_appeal: false, chat_banned_until: null}
            : []));
        render(<MemoryRouter><ModerationPage/></MemoryRouter>);
        expect(await screen.findByTestId('mod-needs-appointment')).toHaveTextContent('site owner confirms it');
        expect(screen.queryByTestId('mod-queue')).not.toBeInTheDocument();
    });
});

// Task 48.17: the page's remaining states - a moderator who still has to set up two-step sign-in, an empty queue, and an
// appeal that could not be sent (said in the page, the text kept).
describe('moderation: setup, empty queue and a failed appeal', () => {
    it('a moderator without two-step sign-in is pointed to the settings and sees no queue', async () => {
        stub((url) => (url.endsWith('/me')
            ? {is_moderator: false, moderator_needs_two_factor: true, moderator_needs_appointment: false,
                is_cheater: false, open_appeal: false, chat_banned_until: null}
            : []));
        render(<MemoryRouter><ModerationPage/></MemoryRouter>);
        const notice = await screen.findByTestId('mod-needs-two-step');
        expect(notice.querySelector('a')).toHaveAttribute('href', '/settings#two-step');
        expect(screen.queryByTestId('mod-queue')).not.toBeInTheDocument();
    });

    it('an empty queue says so', async () => {
        stub((url) => (url.endsWith('/me')
            ? {is_moderator: true, is_cheater: false, open_appeal: false, chat_banned_until: null}
            : url.endsWith('/queue') ? {reports: []} : url.endsWith('/summary') ? SUMMARY : {entries: []}));
        render(<MemoryRouter><ModerationPage/></MemoryRouter>);
        expect(await screen.findByTestId('mod-queue')).toHaveTextContent('The queue is empty.');
        expect(screen.queryByTestId(/^mod-item-/)).not.toBeInTheDocument();
    });

    it('a failed appeal is said in the page and nothing is marked as sent', async () => {
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            if (init?.method === 'POST') {
                return {ok: false, status: 503, json: async () => ({detail: {code: 'internal_error', params: {}}})} as Response;
            }
            return {ok: true, status: 200, json: async () => (String(url).endsWith('/me')
                ? {is_moderator: false, is_cheater: true, open_appeal: false, chat_banned_until: null} : [])} as Response;
        }));
        render(<MemoryRouter><ModerationPage/></MemoryRouter>);
        fireEvent.change(await screen.findByTestId('appeal-text'), {target: {value: 'played myself'}});
        await act(async () => fireEvent.click(screen.getByRole('button', {name: 'File an appeal'})));
        expect(await screen.findByRole('alert')).toBeInTheDocument();
        expect(screen.getByTestId('appeal-text')).toHaveValue('played myself');
    });
});
