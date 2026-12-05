// --- FILE: frontend/src/services/botGameTabs.ts ---
// One bot game per browser across tabs (task 41.8). A bot game lives in the browser (its snapshot in localStorage,
// services/botGameSnapshot.ts); a second tab used to resume the same snapshot, and the game went on twice - for a
// tournament or ladder game the result could be reported twice. The tab that plays the game answers a "who has it?"
// question on a BroadcastChannel; a tab about to resume asks first and leaves the game to its owner if one answers
// within ASK_WAIT_MS. Without BroadcastChannel (an old browser) nothing changes: the tab resumes as before.

/** The channel's name: one per origin, shared by all the player's tabs. */
export const BOT_GAME_CHANNEL = 'regence-bot-game';
/** How long a tab waits for the owner's answer before it resumes the snapshot itself: an answer takes a few ms. */
export const ASK_WAIT_MS = 150;

type Message = { type: 'who' } | { type: 'here' };

export type ChannelFactory = (name: string) => BroadcastChannel | null;

const defaultChannel: ChannelFactory = (name) => (typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(name));

/** This tab plays the bot game: it answers the other tabs' question until the returned release is called. */
export function holdBotGame(open: ChannelFactory = defaultChannel): () => void {
    const channel = open(BOT_GAME_CHANNEL);
    if (!channel) return () => undefined;
    channel.onmessage = (event: MessageEvent<Message>) => {
        if (event.data?.type === 'who') channel.postMessage({type: 'here'} satisfies Message);
    };
    return () => channel.close();
}

/** Whether another tab of this browser is playing the bot game now (it answered within waitMs). */
export async function botGameHeldElsewhere(open: ChannelFactory = defaultChannel, waitMs = ASK_WAIT_MS): Promise<boolean> {
    const channel = open(BOT_GAME_CHANNEL);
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
