// --- FILE: frontend/src/components/PresenceDot.tsx ---
// The player status dot (task 44.1). The look - the owner's choice of 08.12.2026 on the mockups, with the owner's request of
// 23.12.2026 (task 44.16, variant B of the owner's choice) - one short word on one line: a glowing green dot - online, a
// glowing yellow one - playing (busy for a challenge), a quiet hollow grey ring - offline (the most common state, so it
// does not shout on every avatar), nothing - hidden or unknown (services/presence.ts has who sees what).
// Three shapes:
// * "badge" - on the corner of an avatar (the parent is `relative`): dense lists - leaderboard, profile photo; `large`
//   for the big avatar of the profile's new header (task 44.2);
// * "dot" - the dot alone before a name, the label as its tooltip: the player search, the lobby, the game chat, the
//   watch page, a club's members and the boards of a conference match (task 44.1, step 2);
// * "inline" - the dot and the label in a row: the profile line, a card, the arena standings (whose every row keeps
//   the same slot for it, so the names stand in one column).
// A playing player's labelled dot is a link that opens the live game to watch (the main board, state.spectate - the same
// way as the watch page). Colours differ in lightness too, not hue alone; the label is also the accessible name.
// A place passes every name it shows: a hidden child ("?" or no name) and an erased account are never asked about.
// NameWithStatus binds a "dot" to the name it belongs to in running text (the lobby, the chat, the watch page, a match
// board): one inline box, so a line never breaks between the dot and the name (the watch page's narrow cards left the
// dot at the end of one line and the name on the next); a long name still wraps inside the box.

import type {ReactNode} from 'react';
import {Link} from 'react-router-dom';
import {useI18n} from '../i18n';
import {usePresence, type PresenceStatus} from '../services/presence';
import {isDeletedPlayer} from '../config/players';
import {isHiddenPlayer} from './PlayerNameLink';

type Shape = 'badge' | 'dot' | 'inline';

const DOT: Record<PresenceStatus, string> = {
    online: 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.8)]',
    playing: 'bg-yellow-300 shadow-[0_0_8px_rgba(253,224,71,0.8)]',
    offline: 'bg-transparent border-2 border-stone-500',
};

const LABEL: Record<PresenceStatus, string> = {
    online: 'text-emerald-300',
    playing: 'text-yellow-200',
    offline: 'text-stone-400',
};

// The badge's size and its ring (the gap between the dot and the avatar) - for a small avatar and for the big one.
const BADGE_SIZE = {
    small: 'w-3.5 h-3.5 ring-2 -right-1 -bottom-1',
    large: 'w-7 h-7 ring-4 -right-1.5 -bottom-1.5',
} as const;

export function PresenceDot({username, shape = 'inline', className = '', large = false}: {
    username: string | null | undefined; shape?: Shape; className?: string;
    /** The big badge (shape "badge" only): for an avatar of about 9 rem. */
    large?: boolean;
}) {
    const {t} = useI18n();
    const presence = usePresence(isHiddenPlayer(username) || isDeletedPlayer(username) ? null : username);
    if (!presence) return null;
    const {status, game_id: gameId} = presence;
    const label = t(`presence.${status}`);

    if (shape === 'badge') {
        return (
            <span role="img" aria-label={label} title={label} data-testid="presence-dot" data-status={status}
                  className={`absolute ${BADGE_SIZE[large ? 'large' : 'small']} rounded-full ring-room-dark box-border ${DOT[status]} ${className}`}/>
        );
    }

    if (shape === 'dot') {
        return (
            <span role="img" aria-label={label} title={label} data-testid="presence-dot" data-status={status}
                  className={`inline-block w-2 h-2 rounded-full box-border shrink-0 ${DOT[status]} ${className}`}/>
        );
    }

    const body = (
        <>
            <span aria-hidden="true" className={`inline-block w-2.5 h-2.5 rounded-full box-border shrink-0 ${DOT[status]}`}/>
            <span className={`text-[11px] leading-tight font-semibold whitespace-nowrap ${LABEL[status]}`}>{label}</span>
        </>
    );
    const common = `inline-flex flex-row items-center gap-1.5 whitespace-nowrap ${className}`;

    if (status === 'playing' && gameId !== null) {
        return (
            <Link to="/" state={{spectate: gameId}} title={t('presence.watch')} data-testid="presence-dot" data-status={status}
                  className={`${common} hover:opacity-80`}>
                {body}
            </Link>
        );
    }
    return <span className={common} data-testid="presence-dot" data-status={status}>{body}</span>;
}

/**
 * A name and its status dot as one inline box: the dot before the name, or after it on the right-hand side of a mirrored
 * row (after). The name keeps the surrounding text's baseline; the dot is centred on it. Without a status only the name.
 */
export function NameWithStatus({username, children, after = false, className = ''}: {
    username: string | null | undefined; children: ReactNode; after?: boolean; className?: string;
}) {
    const dot = <PresenceDot username={username} shape="dot" className="self-center"/>;
    return (
        <span className={`inline-flex items-baseline gap-1 max-w-full ${className}`}>
            {after ? <>{children}{dot}</> : <>{dot}{children}</>}
        </span>
    );
}
