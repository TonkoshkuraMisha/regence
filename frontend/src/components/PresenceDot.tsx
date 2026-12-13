// --- FILE: frontend/src/components/PresenceDot.tsx ---
// The player status dot (task 44.1; the look - the owner's choice of 08.12.2026 on the mockups): a glowing green dot -
// online, a glowing blue one - playing, a hollow ring - offline, nothing - hidden or unknown (services/presence.ts has who
// sees what). Four shapes:
// * "badge" - on the corner of an avatar (the parent is `relative`): dense lists - leaderboard, profile photo;
// * "dot" - the dot alone before a name, the label as its tooltip: the player search;
// * "stacked" - the dot with a small label under it: tables without avatars - the arena standings;
// * "inline" - the dot and the label in a row: the profile line, a card.
// A playing player's labelled dot is a link that opens the live game to watch (the main board, state.spectate - the same
// way as the watch page). Colours differ in lightness too, not hue alone; the label is also the accessible name.

import {Link} from 'react-router-dom';
import {useI18n} from '../i18n';
import {usePresence, type PresenceStatus} from '../services/presence';

type Shape = 'badge' | 'dot' | 'stacked' | 'inline';

const DOT: Record<PresenceStatus, string> = {
    online: 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.8)]',
    playing: 'bg-sky-400 shadow-[0_0_8px_rgba(56,189,248,0.8)]',
    offline: 'bg-transparent border-2 border-stone-500',
};

const LABEL: Record<PresenceStatus, string> = {
    online: 'text-emerald-300',
    playing: 'text-sky-300',
    offline: 'text-stone-400',
};

export function PresenceDot({username, shape = 'inline', className = ''}: {
    username: string; shape?: Shape; className?: string;
}) {
    const {t} = useI18n();
    const presence = usePresence(username);
    if (!presence) return null;
    const {status, game_id: gameId} = presence;
    const label = t(`presence.${status}`);

    if (shape === 'badge') {
        return (
            <span role="img" aria-label={label} title={label} data-testid="presence-dot" data-status={status}
                  className={`absolute -right-1 -bottom-1 w-3.5 h-3.5 rounded-full ring-2 ring-room-dark box-border ${DOT[status]} ${className}`}/>
        );
    }

    if (shape === 'dot') {
        return (
            <span role="img" aria-label={label} title={label} data-testid="presence-dot" data-status={status}
                  className={`inline-block w-2 h-2 rounded-full box-border shrink-0 ${DOT[status]} ${className}`}/>
        );
    }

    const dot = <span aria-hidden="true" className={`inline-block w-2.5 h-2.5 rounded-full box-border shrink-0 ${DOT[status]}`}/>;
    const text = <span className={`text-[11px] leading-tight font-semibold whitespace-nowrap ${LABEL[status]}`}>{label}</span>;
    const layout = shape === 'stacked' ? 'flex-col gap-0.5' : 'flex-row gap-1.5';
    const body = <>{dot}{text}</>;
    const common = `inline-flex items-center ${layout} ${className}`;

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
