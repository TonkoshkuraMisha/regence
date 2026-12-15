// --- FILE: frontend/src/components/PlayerNameLink.tsx ---
// A player's name as a link to their profile - or no link: "Hidden player" for a player the server hid from this viewer
// (task 44.5; owner decision of 08.12.2026: a child's profile is closed to strangers - the name is null in a game list,
// src/api/profile.py <side>_hidden), "Unknown player" for "?" - the PGN standard's "unknown", which a library game may
// carry as well as a hidden child's game (src/services/kid_mode.hide_in_pgn), so it does not claim anyone was hidden.
// A deleted account ("deleted_<id>", config/players.ts) is "Deleted player", without a link - it has no profile.
// Bots and archive names keep their own translated text (config/players.ts).
// A player's name is never cut with "..." (owner request of 08.12.2026): where it does not fit, it wraps onto the next line
// (NAME_WRAP). Names are at most 30 characters (src/schemas/user.py, USERNAME_MAX_LENGTH), so two lines always hold one.
// A guard test (tests/test_player_names_not_truncated.py) fails on a truncated name anywhere in the client.

import type {MouseEvent} from 'react';
import {Link} from 'react-router-dom';
import {useI18n} from '../i18n';
import {displayPlayerName, isDeletedPlayer} from '../config/players';

/** How a player's name breaks when the line is too narrow: anywhere, onto the next line - never an ellipsis. */
export const NAME_WRAP = 'wrap-anywhere';

/** "Unknown" in a PGN header (the PGN standard), also what the server writes for a hidden player. */
export const UNKNOWN_PGN_NAME = '?';

/** Whether a name stands for no visible player (hidden by the server, or unknown in the PGN): no profile link. */
export function isHiddenPlayer(name: string | null | undefined): boolean {
    return !name || name === UNKNOWN_PGN_NAME;
}

/** The text of a player's name in a table: "Hidden player", "Unknown player" or the (translated) name - no link. */
export function playerLabel(name: string | null | undefined, t: ReturnType<typeof useI18n>['t']): string {
    if (!isHiddenPlayer(name)) return displayPlayerName(name, t);
    return t(name === UNKNOWN_PGN_NAME ? 'common.unknownPlayer' : 'common.hiddenPlayer');
}

export function PlayerNameLink({name, className = '', onClick}: {
    name: string | null | undefined; className?: string; onClick?: (event: MouseEvent) => void;
}) {
    const {t} = useI18n();
    if (isHiddenPlayer(name) || isDeletedPlayer(name)) {
        return (
            <span className={`italic ${NAME_WRAP} ${className}`} data-testid={isDeletedPlayer(name) ? 'deleted-player' : 'hidden-player'}>
                {playerLabel(name, t)}
            </span>
        );
    }
    return (
        <Link to={`/profile/${encodeURIComponent(name!)}`} onClick={onClick} className={`${NAME_WRAP} ${className}`}>
            {displayPlayerName(name, t)}
        </Link>
    );
}
