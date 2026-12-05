// --- FILE: frontend/src/services/botGameTabs.ts ---
// One owner of the bot game snapshot per browser (task 41.8). A bot game lives in the browser (its snapshot in
// localStorage, services/botGameSnapshot.ts) and every tab of the site shares that one snapshot. Only the tab that owns
// it may resume it, write it or clear it: otherwise a second tab resumed the same game (and a tournament or ladder
// result could be reported twice), or a second tab's own bot game overwrote the first tab's snapshot and erased it at
// its end.
// Ownership is the exclusive Web Lock BOT_GAME_LOCK (navigator.locks): taking it is atomic across tabs, so of two tabs
// opened at once (a browser restoring its session) exactly one gets it, and the browser frees it when the owner tab
// closes. Without Web Locks (an old browser) a weaker fallback asks the other tabs on a BroadcastChannel and waits
// ASK_WAIT_MS for an owner's answer; without either, or where Web Locks refuse to work (a sandboxed frame), the tab
// simply owns the snapshot as before.

/** The Web Lock and the BroadcastChannel name: one per origin, shared by all the player's tabs. */
export const BOT_GAME_LOCK = 'regence-bot-game';
/** Fallback only: how long a tab waits for the owner's answer before it takes the snapshot. */
export const ASK_WAIT_MS = 150;

/** Gives the snapshot back: another tab (or this one later) may take it. */
export type Release = () => void;

type Message = { type: 'who' } | { type: 'here' };

export type ChannelFactory = (name: string) => BroadcastChannel | null;
export type Locks = Pick<LockManager, 'request'>;

const defaultChannel: ChannelFactory = (name) => (typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(name));
const defaultLocks = (): Locks | null => (typeof navigator !== 'undefined' && navigator.locks ? navigator.locks : null);

/** Fallback owner: answers the other tabs' question until released. */
export function holdBotGame(open: ChannelFactory = defaultChannel): Release {
    const channel = open(BOT_GAME_LOCK);
    if (!channel) return () => undefined;
    channel.onmessage = (event: MessageEvent<Message>) => {
        if (event.data?.type === 'who') channel.postMessage({type: 'here'} satisfies Message);
    };
    return () => channel.close();
}

/** Fallback check: whether another tab answered as the owner within waitMs. */
export async function botGameHeldElsewhere(open: ChannelFactory = defaultChannel, waitMs = ASK_WAIT_MS): Promise<boolean> {
    const channel = open(BOT_GAME_LOCK);
    if (!channel) return false;
    try {
        return await new Promise<boolean>((resolve) => {
            const timer = setTimeout(() => resolve(false), waitMs);
            channel.onmessage = (event: MessageEvent<Message>) => {
                if (event.data?.type === 'here') {
                    clearTimeout(timer);
                    resolve(true);
                }
            };
            channel.postMessage({type: 'who'} satisfies Message);
        });
    } finally {
        channel.close();
    }
}

/** The owner without a lock: where Web Locks refuse to work (a sandboxed frame) the tab owns the snapshot, as before. */
const OWN_WITHOUT_LOCK: Release = () => undefined;

// A tab's claims run one after another: a claim waits until the lock of the previous one is really free (the browser
// frees it asynchronously after the release), or a re-claim right after a release would find this tab's own lock held.
// Keyed by the lock manager - one per tab (navigator.locks); tests give each simulated tab its own.
const previousFreed = new WeakMap<object, Promise<void>>();

/**
 * Takes the snapshot for this tab: the release when it is free, null when another tab owns it. With Web Locks the
 * answer is atomic across tabs; the fallback asks the other tabs first.
 */
export async function claimBotGame(locks: Locks | null = defaultLocks(), open: ChannelFactory = defaultChannel): Promise<Release | null> {
    if (!locks) return (await botGameHeldElsewhere(open)) ? null : holdBotGame(open);
    const previous = previousFreed.get(locks) ?? Promise.resolve();
    let markFreed: () => void = () => undefined;
    previousFreed.set(locks, new Promise<void>((resolve) => {
        markFreed = resolve;
    }));
    await previous;
    return new Promise<Release | null>((resolve) => {
        let request: Promise<unknown>;
        try {
            request = locks.request(BOT_GAME_LOCK, {ifAvailable: true}, (lock) => {
                if (!lock) {
                    resolve(null);
                    return undefined;
                }
                // The lock is held while this promise is pending; the release settles it.
                return new Promise<void>((done) => resolve(() => done()));
            });
        } catch (error) {
            console.warn('Bot game lock unavailable, this tab keeps the snapshot', error);
            markFreed();
            resolve(OWN_WITHOUT_LOCK);
            return;
        }
        // Settles when the lock is free again (or was never granted).
        Promise.resolve(request).then(markFreed, (error: unknown) => {
            console.warn('Bot game lock request failed, this tab keeps the snapshot', error);
            markFreed();
            resolve(OWN_WITHOUT_LOCK);
        });
    });
}
