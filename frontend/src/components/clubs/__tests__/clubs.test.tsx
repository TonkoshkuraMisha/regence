// Coaching club pages (task 25.3): the list shows the player's clubs and opens a new one; the invite page shows the
// club with the consent note and joins by the code; the coach's club page shows the invite code, the progress table
// counted by the course facts and gives a homework picked from the catalogue; a student sees checks on done exercises.
// Club pages (26.2): the list shows the public catalogue, an outsider sees the public page of a listed club and joins.
// Waiting memberships (39.173): the list shows them apart; a child sends the guardian the letter again, a player whose kid
// mode is off comes back, either withdraws the request; the invite page of a waiting request does the same.

import {act, fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {ClubsPage} from '../ClubsPage';
import {ClubJoinPage} from '../ClubJoinPage';
import {ClubPage} from '../ClubPage';
import {setToken} from '../../../services/authToken';
import {setKidModeOn} from '../../../services/kidMode';
import type {ClubCard, ClubProgress, ClubView} from '../../../services/clubs';
import {answerPresence, forgetPresence} from '../../../test/presence';

const CLUB: ClubView = {
    id: 7, name: 'Kyiv juniors', about: '', coach: 'coach', students: 1, is_coach: true, listed: false, public: false,
    members: ['ann'],
    max_students: 60, max_items: 12, invite_code: 'ABCD2345',
    assignments: [{id: 3, title: 'Pins', note: 'Before Friday', due_at: null, created_at: null,
        items: [{kind: 'lesson', id: 'tactics-pin'}, {kind: 'theme', id: 'pin'}]}],
};
const PROGRESS: ClubProgress = {
    club_id: 7, active_days: 30, students: [{
        username: 'ann', puzzle_rating: 1430, ratings: {blitz: 1250, rapid: 1300, classical: 1200}, games_recent: 4,
        last_game_at: null, facts: {lessons: ['tactics-pin'], themes: [], trainers: [], exams: {}},
    }],
};

type Call = { url: string; method: string; body: unknown };

function stub(respond: (url: string, method: string) => unknown) {
    const calls: Call[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        calls.push({url, method, body: init?.body ? JSON.parse(String(init.body)) : null});
        return {ok: true, status: 200, json: async () => respond(url, method)} as Response;
    }));
    return calls;
}

function renderAt(path: string) {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes>
                <Route path="/clubs" element={<ClubsPage/>}/>
                <Route path="/clubs/join/:code" element={<ClubJoinPage/>}/>
                <Route path="/clubs/:id" element={<ClubPage/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

beforeEach(() => setToken('jwt'));
afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
    setKidModeOn(false);
});

describe('ClubsPage', () => {
    it('lists the clubs and opens a new one', async () => {
        const calls = stub((url, method) => (url.endsWith('/progress') ? PROGRESS : method === 'POST' || url.endsWith('/clubs/9') ? {...CLUB, id: 9}
            : url.endsWith('/catalog') ? {clubs: [{...CLUB, id: 11, name: 'Open school', is_coach: false, listed: true}]}
            : {coached: [], joined: [{...CLUB, is_coach: false}], max_clubs: 5}));
        renderAt('/clubs');
        expect(await screen.findByTestId('club-card-7')).toBeInTheDocument();
        expect(await screen.findByTestId('club-card-11')).toHaveTextContent('Open school');
        fireEvent.change(screen.getByTestId('club-name'), {target: {value: 'Chess school'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('club-create'));
        });
        const post = calls.find((c) => c.method === 'POST');
        expect(post?.url).toMatch(/\/api\/v1\/clubs$/);
        expect(post?.body).toEqual({name: 'Chess school', about: ''});
        expect(await screen.findByTestId('club-page')).toBeInTheDocument();
    });

    it('in kid mode a note replaces the form to open a club; joining with a code stays (task 39.171)', async () => {
        setKidModeOn(true);
        stub((url) => (url.endsWith('/catalog') ? {clubs: []} : {coached: [], joined: [], max_clubs: 5}));
        renderAt('/clubs');
        expect(await screen.findByTestId('club-form-kid-mode')).toHaveTextContent('Kid mode: you cannot open a club.');
        expect(screen.queryByTestId('club-form')).toBeNull();
        expect(screen.getByTestId('club-join-form')).toBeInTheDocument();
    });

    const WAITING = {...CLUB, id: 12, name: 'Lviv knights', is_coach: false};
    const SENT = {pending_guardian: true, club_id: 12, club: 'Lviv knights', email: 'f***@example.org'};
    const mineWith = (pending: ClubCard[]) => (url: string, method: string) => (
        method === 'POST' ? SENT : url.endsWith('/catalog') ? {clubs: []} : {coached: [], joined: [], pending, max_clubs: 5});

    it('lists the clubs that wait for the guardian, and a child sends the letter again (task 39.173)', async () => {
        setKidModeOn(true);
        const calls = stub(mineWith([WAITING]));
        renderAt('/clubs');
        const section = await screen.findByTestId('clubs-waiting');
        expect(section).toHaveTextContent('Waiting for the guardian’s consent');
        expect(section).toHaveTextContent('If the letter is lost, send it again.');
        // Not a link: the club page opens only once the membership is real.
        expect(within(section).getByTestId('club-card-12').closest('a')).toBeNull();
        expect(screen.getByTestId('club-rejoin-12')).toHaveTextContent('Send the letter again');
        await act(async () => {
            fireEvent.click(screen.getByTestId('club-rejoin-12'));
        });
        expect(calls.find((c) => c.method === 'POST')?.url).toMatch(/\/clubs\/12\/rejoin$/);
        expect(screen.getByTestId('club-guardian-sent')).toHaveTextContent('f***@example.org');
    });

    it('with kid mode off the player comes back to a waiting club and lands on its page (task 39.173)', async () => {
        stub((url, method) => (method === 'POST' ? {...WAITING, members: ['ann', 'me']}
            : url.endsWith('/clubs/12') ? {...WAITING, members: ['ann', 'me']} : mineWith([WAITING])(url, 'GET')));
        renderAt('/clubs');
        expect(await screen.findByTestId('clubs-waiting')).toHaveTextContent('you can come back to these clubs yourself');
        expect(screen.getByTestId('club-rejoin-12')).toHaveTextContent('Come back');
        await act(async () => {
            fireEvent.click(screen.getByTestId('club-rejoin-12'));
        });
        expect(await screen.findByTestId('club-page')).toBeInTheDocument();
    });

    it('withdrawing a waiting request asks the server and drops the club from the list (task 39.173)', async () => {
        let pending: ClubCard[] = [WAITING];
        const calls = stub((url, method) => {
            if (method === 'DELETE') pending = [];
            return mineWith(pending)(url, 'GET');
        });
        renderAt('/clubs');
        await screen.findByTestId('clubs-waiting');
        await act(async () => {
            fireEvent.click(screen.getByTestId('club-withdraw-12'));
        });
        expect(calls.find((c) => c.method === 'DELETE')?.url).toMatch(/\/clubs\/12\/membership$/);
        expect(screen.queryByTestId('clubs-waiting')).toBeNull();
    });

    it('an API older than this client (no "pending") still shows the page', async () => {
        stub((url) => (url.endsWith('/catalog') ? {clubs: []} : {coached: [], joined: [], max_clubs: 5}));
        renderAt('/clubs');
        expect(await screen.findByTestId('club-join-form')).toBeInTheDocument();
        expect(screen.queryByTestId('clubs-waiting')).toBeNull();
    });
});

describe('ClubJoinPage', () => {
    it('shows the club with the consent note and joins by the code', async () => {
        const calls = stub((url, method) => (method === 'POST' ? {...CLUB, is_coach: false}
            : url.includes('/join/') ? {...CLUB, is_coach: false, joined: false} : {...CLUB, is_coach: false}));
        renderAt('/clubs/join/ABCD2345');
        expect(await screen.findByText('Kyiv juniors')).toBeInTheDocument();
        await act(async () => {
            fireEvent.click(screen.getByTestId('club-join-confirm'));
        });
        expect(calls.find((c) => c.method === 'POST')?.body).toEqual({code: 'ABCD2345'});
    });

    const WAITING_PREVIEW = {...CLUB, is_coach: false, joined: false, pending_guardian: true};
    const SENT = {pending_guardian: true, club_id: 7, club: 'Kyiv juniors', email: 'f***@example.org'};

    it('a child whose request waits sends the guardian the letter again (task 39.173)', async () => {
        setKidModeOn(true);
        const calls = stub((_url, method) => (method === 'POST' ? SENT : WAITING_PREVIEW));
        renderAt('/clubs/join/ABCD2345');
        expect(await screen.findByTestId('club-guardian-waiting')).toBeInTheDocument();
        await act(async () => {
            fireEvent.click(screen.getByTestId('club-ask-again'));
        });
        expect(calls.find((c) => c.method === 'POST')?.body).toEqual({code: 'ABCD2345'});
        expect(screen.getByTestId('club-guardian-sent')).toHaveTextContent('f***@example.org');
    });

    it('with kid mode off a request that still waits is joined like any other (task 39.173)', async () => {
        const calls = stub((_url, method) => (method === 'POST' ? {...CLUB, is_coach: false} : WAITING_PREVIEW));
        renderAt('/clubs/join/ABCD2345');
        expect(await screen.findByTestId('club-join-confirm')).toBeInTheDocument();
        expect(screen.queryByTestId('club-guardian-waiting')).toBeNull();
        await act(async () => {
            fireEvent.click(screen.getByTestId('club-join-confirm'));
        });
        expect(calls.find((c) => c.method === 'POST')?.body).toEqual({code: 'ABCD2345'});
    });
});

describe('ClubPage', () => {
    it('gives the coach the invite code, the progress table and the homework form', async () => {
        const calls = stub((url, method) => (method === 'POST' ? CLUB.assignments[0]
            : url.endsWith('/progress') ? PROGRESS : CLUB));
        renderAt('/clubs/7');
        expect(await screen.findByTestId('club-invite-code')).toHaveTextContent('ABCD2345');
        expect(await screen.findByTestId('progress-ann')).toHaveTextContent('1 of 2');

        fireEvent.change(screen.getByTestId('homework-title'), {target: {value: 'Forks'}});
        fireEvent.change(screen.getByTestId('homework-pick'), {target: {value: 'theme:fork'}});
        fireEvent.click(screen.getByTestId('homework-add'));
        await act(async () => {
            fireEvent.click(screen.getByTestId('homework-submit'));
        });
        const post = calls.find((c) => c.method === 'POST');
        expect(post?.url).toMatch(/\/clubs\/7\/assignments$/);
        expect(post?.body).toEqual({title: 'Forks', note: '', due_at: null, items: [{kind: 'theme', id: 'fork'}]});
    });

    it('a coach in kid mode gets notes instead of the homework form and the text fields; disbanding stays (task 39.171)', async () => {
        setKidModeOn(true);
        stub((url) => (url.endsWith('/progress') ? PROGRESS : CLUB));
        renderAt('/clubs/7');
        expect(await screen.findByTestId('homework-kid-mode')).toHaveTextContent('Kid mode: you cannot give homework.');
        expect(screen.queryByTestId('homework-form')).toBeNull();
        expect(screen.getByTestId('club-settings-kid-mode')).toHaveTextContent('stay as they are');
        expect(screen.queryByTestId('club-listed')).toBeNull();
        expect(screen.getByTestId('club-disband')).toBeInTheDocument();
        expect(screen.getByTestId('club-invite-code')).toHaveTextContent('ABCD2345');
    });

    it('shows a classmate the server hid as "Hidden player", without a profile link (task 39.91)', async () => {
        stub(() => ({...CLUB, is_coach: false, invite_code: undefined, members: ['ann', null]}));
        renderAt('/clubs/7');
        const members = await screen.findByTestId('club-members');
        expect(members).toHaveTextContent('ann');
        expect(members.querySelector('[data-testid="hidden-player"]')).toHaveTextContent('Hidden player');
        expect(members.querySelectorAll('a')).toHaveLength(1);
    });

    it('names a child coach the server hid as "Hidden player" and heads the hidden homework "Homework" (task 39.162)', async () => {
        const hidden = {...CLUB.assignments[0], title: '', note: '', text_hidden: true};
        stub((url) => (url.endsWith('/clubs')
            ? {coached: [], joined: [{...CLUB, is_coach: false, coach: null, coach_hidden: true}], max_clubs: 5}
            : {...CLUB, is_coach: false, invite_code: undefined, coach: null, coach_hidden: true, about: '',
                assignments: [hidden]}));
        renderAt('/clubs/7');
        expect(await screen.findByText('Coach: Hidden player')).toBeInTheDocument();
        expect(screen.queryByText('Coach: ?')).toBeNull();
        const homework = screen.getByTestId('homework-3');
        expect(homework.querySelector('h3')).toHaveTextContent('Homework');
        expect(homework.querySelectorAll('a')).toHaveLength(2);   // the exercises stay
        expect(homework.querySelector('button')).toBeNull();      // no words to report
    });

    it('shows an outsider the public page of a listed club and joins without the code', async () => {
        const outside = {id: 7, name: 'Open school', about: 'Everyone welcome', coach: 'coach', students: 3, is_coach: false,
            listed: true, public: true};
        const calls = stub((_url, method) => (method === 'POST' ? {...CLUB, is_coach: false} : outside));
        renderAt('/clubs/7');
        expect(await screen.findByTestId('club-public')).toHaveTextContent('Everyone welcome');
        expect(screen.queryByTestId('club-homework')).not.toBeInTheDocument();
        await act(async () => {
            fireEvent.click(screen.getByTestId('club-join-listed'));
        });
        expect(calls.find((c) => c.method === 'POST')?.url).toMatch(/\/clubs\/7\/join$/);
    });

    it('marks a student’s done exercises', async () => {
        stub((url) => (url.includes('/learn/course-progress') ? PROGRESS.students[0].facts
            : {...CLUB, is_coach: false, invite_code: undefined}));
        renderAt('/clubs/7');
        const homework = await screen.findByTestId('homework-3');
        expect(screen.queryByTestId('club-invite-code')).not.toBeInTheDocument();
        expect(await screen.findAllByLabelText(/done/i)).toHaveLength(1);
        expect(homework).toHaveTextContent('Before Friday');
        expect(screen.getByTestId('club-leave')).toBeInTheDocument();
    });
});

// Task 48.17: the club page's own actions - leaving, disbanding (with its confirmation), copying the invite link, and a
// failure said in the page instead of a crash.
describe('ClubPage: leaving, disbanding, the invite link and failures', () => {
    const lists = (url: string) => (url.endsWith('/clubs') || url.endsWith('/clubs/') ? {coached: [], joined: [], max_clubs: 5}
        : url.endsWith('/catalog') ? {clubs: []} : null);

    it('a student leaves the club and lands on the club list', async () => {
        const calls = stub((url, method) => (method === 'DELETE' ? null : lists(url)
            ?? {...CLUB, is_coach: false, invite_code: undefined}));
        renderAt('/clubs/7');
        const leaveButton = await screen.findByTestId('club-leave');
        await act(async () => fireEvent.click(leaveButton));
        expect(calls.find((c) => c.method === 'DELETE')?.url).toMatch(/\/clubs\/7\/membership$/);
        expect(await screen.findByTestId('clubs-page')).toBeInTheDocument();
    });

    it('a failed leave is said in the page and the player stays', async () => {
        vi.stubGlobal('fetch', vi.fn(async (_input: string | URL | Request, init?: RequestInit) => {
            if (init?.method === 'DELETE') {
                return {ok: false, status: 409, json: async () => ({detail: {code: 'internal_error', params: {}}})} as Response;
            }
            return {ok: true, status: 200, json: async () => ({...CLUB, is_coach: false, invite_code: undefined})} as Response;
        }));
        renderAt('/clubs/7');
        const leaveButton = await screen.findByTestId('club-leave');
        await act(async () => fireEvent.click(leaveButton));
        expect(await screen.findByRole('alert')).toBeInTheDocument();
        expect(screen.getByTestId('club-page')).toBeInTheDocument();
    });

    it('disbanding asks first: "no" keeps the club, "yes" disbands it', async () => {
        const calls = stub((url, method) => (method === 'DELETE' ? null : url.endsWith('/progress') ? PROGRESS
            : lists(url) ?? CLUB));
        const ask = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
        renderAt('/clubs/7');
        const disbandButton = await screen.findByTestId('club-disband');
        await act(async () => fireEvent.click(disbandButton));
        expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
        await act(async () => fireEvent.click(disbandButton));
        expect(ask).toHaveBeenCalledTimes(2);
        expect(calls.find((c) => c.method === 'DELETE')?.url).toMatch(/\/clubs\/7$/);
        expect(await screen.findByTestId('clubs-page')).toBeInTheDocument();
        ask.mockRestore();
    });

    it('the coach copies the invite link', async () => {
        stub((url) => (url.endsWith('/progress') ? PROGRESS : CLUB));
        const writeText = vi.fn(async () => undefined);
        Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {writeText}});
        renderAt('/clubs/7');
        await screen.findByTestId('club-invite-code');
        const copyButton = screen.getByTestId('club-invite-code').parentElement!.querySelector('button')!;
        await act(async () => fireEvent.click(copyButton));
        expect(writeText).toHaveBeenCalledWith(expect.stringContaining('/clubs/join/ABCD2345'));
    });

    it('a club that cannot be loaded says why instead of "loading" for ever', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({
            ok: false, status: 404, json: async () => ({detail: {code: 'club_not_found', params: {}}}),
        }) as Response));
        renderAt('/clubs/7');
        expect(await screen.findByRole('alert')).toBeInTheDocument();
    });
});

describe('ClubPage: status dots (task 44.1)', () => {
    afterEach(forgetPresence);

    it('each member the viewer may see carries the status dot; a hidden child none', async () => {
        stub(() => ({...CLUB, is_coach: false, invite_code: undefined, members: ['ann', null]}));
        answerPresence({ann: 'online'});
        renderAt('/clubs/7');
        const members = await screen.findByTestId('club-members');
        await vi.waitFor(() => expect(members.querySelectorAll('[data-testid="presence-dot"]')).toHaveLength(1));
        const dot = members.querySelector('[data-testid="presence-dot"]')!;
        expect(dot).toHaveAttribute('data-status', 'online');
        expect(dot.closest('li')).toHaveTextContent('ann');
    });
});
