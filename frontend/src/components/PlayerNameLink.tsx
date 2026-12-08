// --- FILE: frontend/src/components/PlayerNameLink.tsx ---
// A player's name as a link to their profile - or, for a player the viewer may not see, the words "Hidden player" with
// no link (task 44.5; owner decision of 08.12.2026: a child's profile is closed to strangers). The server marks such a
// player: the name is null in a game list (src/api/profile.py, <side>_hidden) and "?" - the PGN standard's "unknown" -
// in the headers of a downloaded game (src/services/kid_mode.hide_in_pgn). Bots and archive names keep their own
// translated text (config/players.ts).

import type {MouseEvent} from 'react';
import {Link} from 'react-router-dom';
import {useI18n} from '../i18n';
import {displayPlayerName} from '../config/players';

/** The name the server puts in a PGN header for a hidden player. */
export const HIDDEN_PGN_NAME = '?';

/** Whether a name from the server stands for a hidden player. */
export function isHiddenPlayer(name: string | null | undefined): boolean {
    return !name || name === HIDDEN_PGN_NAME;
}

export function PlayerNameLink({name, className = '', onClick}: {
    name: string | null | undefined; className?: string; onClick?: (event: MouseEvent) => void;
}) {
    const {t} = useI18n();
    if (isHiddenPlayer(name)) {
        return <span className={`italic ${className}`} data-testid="hidden-player">{t('common.hiddenPlayer')}</span>;
    }
    return (
        <Link to={`/profile/${encodeURIComponent(name!)}`} onClick={onClick} className={className}>
            {displayPlayerName(name, t)}
        </Link>
    );
}
