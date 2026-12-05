// --- FILE: frontend/src/test/fakeLocks.ts ---
// A stand-in for the browser's Web Locks (navigator.locks) in tests: exclusive locks shared by the "tabs" of one test,
// with ifAvailable answered at once (null when the lock is held), as services/botGameTabs.ts uses them (task 41.8).

export class FakeLocks {
    readonly held = new Set<string>();

    async request(name: string, options: LockOptions, callback: (lock: Lock | null) => unknown): Promise<unknown> {
        if (this.held.has(name)) {
            if (options.ifAvailable) return callback(null);
            throw new Error('FakeLocks: only ifAvailable requests are modelled');
        }
        this.held.add(name);
        try {
            return await callback({name, mode: 'exclusive'} as Lock);
        } finally {
            this.held.delete(name);
        }
    }
}

/** The FakeLocks as the type claimBotGame takes. */
export const asLocks = (locks: FakeLocks) => locks as unknown as Pick<LockManager, 'request'>;
