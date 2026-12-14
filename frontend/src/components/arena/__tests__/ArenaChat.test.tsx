// The tournament chat on the arena page (owner request 13.12.2026): it reads the lines, asks only for new ones after the
// last id, a participant writes, a non-participant reads only, a child sees a note instead of the chat, and another
// player's line carries the report flag. The server decides who may do what (src/api/arenas.py); these tests drive the
// page through its real requests.
import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setToken} from '../../../services/authToken';
import {ArenaChat, CHAT_POLL_MS, CHAT_SHOWN, mergeLines} from '../ArenaChat';
import type {ArenaChatLine} from '../../../services/arenas';

const line = (id: string, from: string, text: string, mine = false): ArenaChatLine => ({id, from, text, at: 0, mine});

function serve(answers: { lines: ArenaChatLine[][]; canWrite?: boolean; kid?: boolean }) {
    const calls: string[] = [];
    let read = 0;
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
        const method = init?.method ?? 'GET';
        calls.push(`${method} ${String(url)}`);
        if (method === 'POST') {
            const {text} = JSON.parse(String(init?.body));
            return {ok: true, status: 200, json: async () => line('9-0', 'me', text, true)} as Response;
        }
        const lines = answers.lines[Math.min(read, answers.lines.length - 1)];
        read += 1;
        return {ok: true, status: 200, json: async () => ({
            lines, can_write: answers.canWrite ?? false, kid_mode: answers.kid ?? false})} as Response;
    }));
    return calls;
}

beforeEach(() => {
    setToken('jwt');
    vi.useFakeTimers({shouldAdvanceTime: true});
});
afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
});

describe('mergeLines', () => {
    it('keeps each line once, in order, and only the last ones', () => {
        expect(mergeLines([line('1-0', 'a', 'x')], [line('1-0', 'a', 'x'), line('2-0', 'b', 'y')]).map((l) => l.id))
            .toEqual(['1-0', '2-0']);
        const many = Array.from({length: CHAT_SHOWN + 3}, (_, i) => line(`${i}-0`, 'a', 'x'));
        expect(mergeLines([], many)).toHaveLength(CHAT_SHOWN);
    });
});

describe('the tournament chat', () => {
    it('shows the lines and then asks only for what is newer than the last one', async () => {
        const calls = serve({lines: [[line('1-0', 'alice', 'good luck'), line('2-0', 'bob', 'thanks')], [line('3-0', 'carol', 'gg')]]});
        render(<ArenaChat arenaId={7} live/>);
        expect(await screen.findByText('good luck')).toBeInTheDocument();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(CHAT_POLL_MS);
        });
        expect(await screen.findByText('gg')).toBeInTheDocument();
        expect(calls.some((c) => c.startsWith('GET') && c.endsWith('/arenas/7/chat?since=2-0'))).toBe(true);
        expect(screen.getAllByTestId('arena-chat-line')).toHaveLength(3);
    });

    it('a participant writes; the line appears at once', async () => {
        const calls = serve({lines: [[]], canWrite: true});
        render(<ArenaChat arenaId={7} live/>);
        fireEvent.change(await screen.findByTestId('arena-chat-input'), {target: {value: 'hello all'}});
        fireEvent.click(screen.getByTestId('arena-chat-send'));
        expect(await screen.findByText('hello all')).toBeInTheDocument();
        expect(calls.some((c) => c.startsWith('POST') && c.endsWith('/arenas/7/chat'))).toBe(true);
        expect(screen.getByTestId('arena-chat-input')).toHaveValue('');
    });

    it('one who is not a participant reads only', async () => {
        serve({lines: [[line('1-0', 'alice', 'hi')]]});
        render(<ArenaChat arenaId={7} live/>);
        expect(await screen.findByTestId('arena-chat-readonly')).toHaveTextContent('Only the participants write here.');
        expect(screen.queryByTestId('arena-chat-input')).toBeNull();
    });

    it('a child sees a note, not the chat', async () => {
        serve({lines: [[]], kid: true});
        render(<ArenaChat arenaId={7} live/>);
        expect(await screen.findByTestId('arena-chat-kid-mode')).toBeInTheDocument();
        expect(screen.queryByTestId('arena-chat-lines')).toBeNull();
        expect(screen.queryByTestId('arena-chat-input')).toBeNull();
    });

    it("another player's line can be reported; one's own cannot", async () => {
        serve({lines: [[line('1-0', 'alice', 'rude words'), line('2-0', 'me', 'mine', true)]], canWrite: true});
        render(<ArenaChat arenaId={7} live/>);
        const [theirs, mine] = await screen.findAllByTestId('arena-chat-line');
        expect(theirs.querySelector('button')).not.toBeNull();
        expect(mine.querySelector('button')).toBeNull();
    });

    it('a finished arena is read once and not polled', async () => {
        const calls = serve({lines: [[line('1-0', 'alice', 'gg')]]});
        render(<ArenaChat arenaId={7} live={false}/>);
        expect(await screen.findByText('gg')).toBeInTheDocument();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(CHAT_POLL_MS * 5);
        });
        expect(calls.filter((c) => c.startsWith('GET'))).toHaveLength(1);
    });

    it("one's own line does not move the cursor past lines of others not read yet (review of the chat PR)", async () => {
        const calls = serve({lines: [[line('5-0', 'alice', 'first')], [line('6-0', 'bob', 'missed?'), line('9-0', 'me', 'mine', true)]],
            canWrite: true});
        render(<ArenaChat arenaId={7} live/>);
        expect(await screen.findByText('first')).toBeInTheDocument();
        fireEvent.change(screen.getByTestId('arena-chat-input'), {target: {value: 'mine'}});
        fireEvent.click(screen.getByTestId('arena-chat-send'));
        expect(await screen.findByText('missed?')).toBeInTheDocument();
        expect(calls.filter((c) => c.startsWith('GET')).every((c) => !c.includes('since=9-0'))).toBe(true);
        expect(screen.getAllByText('mine')).toHaveLength(1);                       // the echo and the poll, once
    });
});
