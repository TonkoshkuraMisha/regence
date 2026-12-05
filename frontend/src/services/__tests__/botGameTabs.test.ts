// One bot game per browser across tabs (task 41.8): a tab about to resume asks first; the tab that plays answers, so the
// game is not resumed twice. A BroadcastChannel stand-in delivers messages between the "tabs" of one test.

import {afterEach, describe, expect, it, vi} from 'vitest';
import {ASK_WAIT_MS, botGameHeldElsewhere, holdBotGame} from '../botGameTabs';

class FakeChannel {
    static open: FakeChannel[] = [];
    onmessage: ((event: MessageEvent) => void) | null = null;
    constructor(readonly name: string) {
        FakeChannel.open.push(this);
    }
    postMessage(data: unknown) {
        for (const other of [...FakeChannel.open]) {
            if (other !== this && other.name === this.name) queueMicrotask(() => other.onmessage?.({data} as MessageEvent));
        }
    }
    close() {
        FakeChannel.open = FakeChannel.open.filter((c) => c !== this);
    }
}

const open = (name: string) => new FakeChannel(name) as unknown as BroadcastChannel;

describe('bot game across tabs (41.8)', () => {
    afterEach(() => {
        FakeChannel.open = [];
        vi.useRealTimers();
    });

    it('a tab playing the game answers, so another tab does not resume it', async () => {
        const release = holdBotGame(open);
        expect(await botGameHeldElsewhere(open)).toBe(true);
        release();
    });

    it('with no tab playing, the snapshot is resumed after a short wait', async () => {
        vi.useFakeTimers();
        const asked = botGameHeldElsewhere(open);
        await vi.advanceTimersByTimeAsync(ASK_WAIT_MS);
        expect(await asked).toBe(false);
        expect(FakeChannel.open).toHaveLength(0);   // the asking channel is closed
    });

    it('a tab that left its game no longer answers', async () => {
        vi.useFakeTimers();
        holdBotGame(open)();
        const asked = botGameHeldElsewhere(open);
        await vi.advanceTimersByTimeAsync(ASK_WAIT_MS);
        expect(await asked).toBe(false);
    });

    it('without BroadcastChannel nothing changes: the tab resumes', async () => {
        expect(await botGameHeldElsewhere(() => null)).toBe(false);
        expect(holdBotGame(() => null)).toBeTypeOf('function');
    });
});
