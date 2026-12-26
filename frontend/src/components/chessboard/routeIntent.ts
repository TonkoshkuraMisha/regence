// --- FILE: frontend/src/components/chessboard/routeIntent.ts ---
// What another page asks the board to do on arrival (task 48.13, step 9): the router's location.state the board reads,
// in one typed place instead of six casts in Chessboard.tsx. Each intent is consumed once and the state is cleared
// (hooks/useRouteIntent.ts), so a reload does not repeat it. Senders: the tournament page
// (tournamentGame), the masters catalog (guestGame), registration (firstGame), a puzzle's "review with the coach"
// (analyzeFen), the "Viewing" page (spectate), a profile's challenge button (challenge), the Play menu (newGame) and the
// old Chess960 address /play/960 (chess960).

import type {TournamentGameStart} from '../../services/tournaments';
import type {FirstGameStart} from '../../services/onboarding';
import type {MasterGameStart} from '../../services/masters';

export interface BoardRouteIntent {
    /** A tournament game with a bot: started once its time control is applied. */
    tournamentGame?: TournamentGameStart;
    /** A game against a master of the past from the catalog (task 28.5). */
    guestGame?: MasterGameStart;
    /** The first game after registration (task 17.8). */
    firstGame?: FirstGameStart;
    /** A position to review with the coach on the free board (13.3). */
    analyzeFen?: string;
    /** A game to watch (16.3). */
    spectate?: number;
    /** A player to challenge with a private invitation (17.1). */
    challenge?: string;
    /** Open the New game window (the Play menu's "New game", task 48.24). */
    newGame?: boolean;
    /** Open the New game window at a game with a historical bot, Chess960 chosen (/play/960, task 48.35). */
    chess960?: boolean;
}

/** The board's intent from location.state; anything that is not an object is no intent. */
export function boardRouteIntent(state: unknown): BoardRouteIntent {
    return state !== null && typeof state === 'object' ? state as BoardRouteIntent : {};
}

/** The route starts a bot game of its own, so a bot game saved in this browser is not resumed over it. */
export function startsBotGame(intent: BoardRouteIntent): boolean {
    return Boolean(intent.tournamentGame || intent.guestGame || intent.firstGame);
}
