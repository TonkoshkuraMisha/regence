// --- FILE: frontend/src/test/fakeLocks.ts ---
// A stand-in for the browser's Web Locks (navigator.locks) in tests: exclusive locks shared by the "tabs" of one test
// (each tab() is one tab's lock manager), ifAvailable answered at once (null when the lock is held) and a lock freed a
// little after its holder lets go, as services/botGameTabs.ts uses them (task 41.8).

export class FakeLocks {
    constructor(readonly held = new Set<string>()) {}

    /** Another tab of the same browser: its own lock manager, the same locks. */
    tab(): FakeLocks {
        return new FakeLocks(this.held);
    }

    async request(name: string, options: LockOptions, callback: (lock: Lock | null) => unknown): Promise<unknown> {
        if (this.held.has(name)) {
            if (options.ifAvailable) return callback(null);
            throw new Error('FakeLocks: only ifAvailable requests are modelled');
        }
        this.held.add(name);
        try {
            return await callback({name, mode: 'exclusive'} as Lock);
        } finally {
            // Like the browser, the lock is freed a little after the holder's promise settles, not at once.
            await Promise.resolve();
            await Promise.resolve();
            this.held.delete(name);
        }
    }
}

/** The FakeLocks as the type claimBotGame takes. */
export const asLocks = (locks: FakeLocks) => locks as unknown as Pick<LockManager, 'request'>;
