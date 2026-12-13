// --- FILE: frontend/src/components/arena/ArenaReturnButton.tsx ---
// The way back to the tournament after an arena game (owner request 13.12.2026: "a big and visible button - back to the
// tournament, where we see the standings and our place"). Shown by Chessboard under the result of a finished game whose
// snapshot named an arena (gameSnapshot.snapshotArena). It opens /arenas/{id} with the router state fromGame, by which
// the arena page scrolls to the player's own row and marks it.
import {Link} from 'react-router-dom';
import {Trophy} from 'lucide-react';
import {useI18n} from '../../i18n';
import {buttonClasses} from '../ui/Button';

/** Router state the arena page reads: the player came from a game and wants to see their place. */
export interface ArenaReturnState {
    fromGame: true;
}

export function ArenaReturnButton({arenaId}: { arenaId: number }) {
    const {t} = useI18n();
    const state: ArenaReturnState = {fromGame: true};
    return (
        <Link to={`/arenas/${arenaId}`} state={state} data-testid="back-to-arena"
              className={buttonClasses('primary', 'lg', 'w-full mb-3 py-3.5 text-lg ring-1 ring-amber-300/60 shadow-lg')}>
            <Trophy size={20}/> {t('arenas.backToArena')}
        </Link>
    );
}
