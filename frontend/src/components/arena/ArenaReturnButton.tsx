// --- FILE: frontend/src/components/arena/ArenaReturnButton.tsx ---
// The way back to the tournament after an arena game (owner request 13.12.2026: "a big and visible button - back to the
// tournament, where we see the standings and our place"). Shown by Chessboard under the result of a finished game whose
// snapshot named an arena (gameSnapshot.snapshotArena). It opens /arenas/{id} with the router state fromGame, by which
// the arena page scrolls to the player's own row and marks it, and autoSearch, by which a timed arena looks for the
// next opponent at once (task 48.23, owner 15.12.2026: the player never has to find the tournament again).
// An arena game the board showed live (`autoReturn`) goes back by itself after ARENA_RETURN_SECONDS, counted down on the
// button. The count runs while the tab is visible (useTick): a hidden tab is not moved away under the player; the tick
// useTick does at once when the tab comes back takes at most one second off the count (the exception its header names).
// Under it, "Pause" (owner request 19.12.2026, as the reference sites have it) goes to the same table without autoSearch:
// the player sees their place and plays on only when they press "Play" again.
import {useEffect, useState} from 'react';
import {Link, useNavigate} from 'react-router-dom';
import {Pause, Trophy} from 'lucide-react';
import {useI18n} from '../../i18n';
import {useTick} from '../../hooks/useTick';
import {buttonClasses} from '../ui/Button';

/** Seconds the result stays on the board before the player is taken back to the arena. */
export const ARENA_RETURN_SECONDS = 5;
const SECOND_MS = 1000;

/**
 * Router state the arena page reads: the player came from a game and wants to see their place; autoSearch - the page
 * starts looking for the next opponent by itself.
 */
export interface ArenaReturnState {
    fromGame: true;
    autoSearch?: boolean;
}

const RETURN_STATE: ArenaReturnState = {fromGame: true, autoSearch: true};
/** "Pause": back to the table and the player's place, no search for the next opponent. */
const PAUSE_STATE: ArenaReturnState = {fromGame: true};

export function ArenaReturnButton({arenaId, autoReturn = false}: { arenaId: number; autoReturn?: boolean }) {
    const {t} = useI18n();
    const navigate = useNavigate();
    const [left, setLeft] = useState(ARENA_RETURN_SECONDS);
    useTick(() => setLeft((seconds) => Math.max(0, seconds - 1)), SECOND_MS, autoReturn && left > 0);
    useEffect(() => {
        if (autoReturn && left === 0) navigate(`/arenas/${arenaId}`, {state: RETURN_STATE});
    }, [autoReturn, left, arenaId, navigate]);
    return (
        <div className="mb-3 flex flex-col items-center gap-1.5">
            <Link to={`/arenas/${arenaId}`} state={RETURN_STATE} data-testid="back-to-arena"
                  className={buttonClasses('primary', 'lg', 'w-full py-3.5 text-lg ring-1 ring-amber-300/60 shadow-lg')}>
                <Trophy size={20}/> {autoReturn ? t('arenas.backToArenaIn', {seconds: left}) : t('arenas.backToArena')}
            </Link>
            <Link to={`/arenas/${arenaId}`} state={PAUSE_STATE} data-testid="arena-pause" title={t('arenas.pauseHint')}
                  className="flex items-center gap-1 text-sm text-boxwood/80 hover:text-amber-300 hover:underline">
                <Pause size={14}/> {t('arenas.pause')}
            </Link>
        </div>
    );
}
