// One owner of the bot game snapshot per browser (task 41.8): with Web Locks exactly one tab takes it, even when two ask
// at the same moment; without them a fallback asks the other tabs on a BroadcastChannel. Stand-ins for both connect the
// "tabs" of one test.

import {afterEach, describe, expect, it, vi} from 'vitest';
import {ASK_WAIT_MS, botGameHeldElsewhere, claimBotGame, holdBotGame} from '../botGameTabs';
import {asLocks, FakeLocks} from '../../test/fakeLocks';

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

describe('the snapshot owner with Web Locks (41.8)', () => {
    it('of two tabs asking at the same moment exactly one owns the snapshot', async () => {
        const browser = new FakeLocks();
        const [first, second] = await Promise.all([claimBotGame(asLocks(browser.tab())), claimBotGame(asLocks(browser.tab()))]);
        expect([first, second].filter(Boolean)).toHaveLength(1);
        (first ?? second)!();
    });

    it('a tab that gives the snapshot back and takes it again at once gets it, not its own old lock', async () => {
        const locks = asLocks(new FakeLocks());
        const owner = await claimBotGame(locks);
        owner!();
        const again = await claimBotGame(locks);   // no waiting in between: the claim waits for the lock to be free
        expect(again).toBeTypeOf('function');
        again!();
    });

    it('while one tab owns it, another gets nothing', async () => {
        const fake = new FakeLocks();
        fake.held.add('regence-bot-game');   // another tab holds the lock
        expect(await claimBotGame(asLocks(fake))).toBeNull();
    });

    it('where Web Locks refuse to work (a sandboxed frame) the tab owns the snapshot as before', async () => {
        const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
        const throwing = {request: () => { throw new DOMException('denied', 'SecurityError'); }};
        expect(await claimBotGame(throwing as unknown as Pick<LockManager, 'request'>)).toBeTypeOf('function');
        const rejecting = {request: () => Promise.reject(new DOMException('denied', 'SecurityError'))};
        expect(await claimBotGame(rejecting as unknown as Pick<LockManager, 'request'>)).toBeTypeOf('function');
        expect(await claimBotGame(asLocks(new FakeLocks()))).toBeTypeOf('function');   // later claims are not stuck
        warn.mockRestore();
    });

    it('without Web Locks the fallback asks the other tabs', async () => {
        const release = holdBotGame(open);
        expect(await claimBotGame(null, open)).toBeNull();
        release();
    });
});

