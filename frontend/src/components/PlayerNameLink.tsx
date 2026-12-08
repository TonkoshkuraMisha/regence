// --- FILE: frontend/src/components/PlayerNameLink.tsx ---
// A player's name as a link to their profile - or no link: "Hidden player" for a player the server hid from this viewer
// (task 44.5; owner decision of 08.12.2026: a child's profile is closed to strangers - the name is null in a game list,
// src/api/profile.py <side>_hidden), "Unknown player" for "?" - the PGN standard's "unknown", which a library game may
// carry as well as a hidden child's game (src/services/kid_mode.hide_in_pgn), so it does not claim anyone was hidden.
// Bots and archive names keep their own translated text (config/players.ts).

import type {MouseEvent} from 'react';
import {Link} from 'react-router-dom';
import {useI18n} from '../i18n';
import {displayPlayerName} from '../config/players';

/** "Unknown" in a PGN header (the PGN standard), also what the server writes for a hidden player. */
export const UNKNOWN_PGN_NAME = '?';

/** Whether a name stands for no visible player (hidden by the server, or unknown in the PGN): no profile link. */
export function isHiddenPlayer(name: string | null | undefined): boolean {
    return !name || name === UNKNOWN_PGN_NAME;
}

export function PlayerNameLink({name, className = '', onClick}: {
    name: string | null | undefined; className?: string; onClick?: (event: MouseEvent) => void;
}) {
    const {t} = useI18n();
    if (isHiddenPlayer(name)) {
        return (
            <span className={`italic ${className}`} data-testid="hidden-player">
                {t(name === UNKNOWN_PGN_NAME ? 'common.unknownPlayer' : 'common.hiddenPlayer')}
            </span>
        );
    }
    return (
        <Link to={`/profile/${encodeURIComponent(name!)}`} onClick={onClick} className={className}>
            {displayPlayerName(name, t)}
        </Link>
    );
}
