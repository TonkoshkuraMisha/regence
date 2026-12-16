// --- FILE: frontend/src/components/nav/ActiveGameBar.tsx ---
// "Your game is on - back to the board" on every page off the board (task 48.24, step 1; owner decision 16.12.2026): a
// player who opened another page during a live game always sees the way back to it, one click. App.tsx renders it for a
// signed-in player; it hides itself on the board screens (BOARD_PATHS), where the game is already in front of the player.
// The live game comes from services/activeGame.ts (GET /profile/games/my-active): asked on every change of page and every
// ACTIVE_GAME_POLL_MS while the tab is visible (useTick), so a game that starts or ends elsewhere shows up within that time.
import {useCallback, useEffect, useRef, useState} from 'react';
import {Link, useLocation} from 'react-router-dom';
import {Swords} from 'lucide-react';
import {useI18n} from '../../i18n';
import {useTick} from '../../hooks/useTick';
import {fetchActiveGame} from '../../services/activeGame';
import type {ActiveGame} from '../../services/activeGame';
import {buttonClasses} from '../ui/Button';

/** How often a page off the board asks whether the player's game is still on. */
export const ACTIVE_GAME_POLL_MS = 20_000;

/** The screens that show the live game themselves: no bar there. */
const BOARD_PATHS = ['/', '/play/960/live'];
const BOARD_PREFIXES = ['/challenge/'];

export function onBoardScreen(pathname: string): boolean {
    return BOARD_PATHS.includes(pathname) || BOARD_PREFIXES.some((prefix) => pathname.startsWith(prefix));
}

export function ActiveGameBar() {
    const {t} = useI18n();
    const {pathname} = useLocation();
    const offBoard = !onBoardScreen(pathname);
    const [game, setGame] = useState<ActiveGame | null>(null);
    // The number of the newest ask: only its answer counts, so a slow older answer that still saw the game cannot bring
    // the bar back after a newer one learned it has ended (cold audit 16.12). Going to a board voids every ask.
    const latest = useRef(0);
    const refresh = useCallback(() => {
        const ask = ++latest.current;
        void fetchActiveGame().then((answer) => {
            if (ask === latest.current) setGame(answer);
        });
    }, []);
    useEffect(() => {
        if (offBoard) refresh();
        else {
            latest.current += 1;
            setGame(null);
        }
    }, [offBoard, pathname, refresh]);
    useTick(refresh, ACTIVE_GAME_POLL_MS, offBoard);

    if (!offBoard || !game) return null;
    return (
        <div role="status" data-testid="active-game-bar"
             className="w-full flex flex-wrap items-center justify-center gap-3 px-3 py-2 bg-emerald-950/90 border-b border-emerald-600/60 text-emerald-100">
            <span className="font-bold">
                {game.opponent ? t('nav.activeGame.withOpponent', {opponent: game.opponent}) : t('nav.activeGame.title')}
            </span>
            <Link to="/" data-testid="active-game-back" className={buttonClasses('primary', 'sm')}>
                <Swords size={16}/> {t('nav.activeGame.back')}
            </Link>
        </div>
    );
}
