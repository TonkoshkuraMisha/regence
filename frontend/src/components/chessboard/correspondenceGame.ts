// --- FILE: frontend/src/components/chessboard/correspondenceGame.ts ---
// The pure rules of a correspondence game on the main board (task 48.36): the position the board shows is the server's
// main line replayed from the start (src/services/correspondence.py keeps the moves in UCI), an answer that comes back
// older than the game on screen is dropped, and the status line is a catalog key with its parameters. A simul board
// is a correspondence game too (its days per move are null, src/services/simuls.py). No network here: the hook
// useCorrespondenceGame.ts asks the server and applies these rules.

import {uciMove} from '../../services/uci';
import type {CorrespondenceGame} from '../../services/correspondence';
import type {MessageKey} from '../../i18n';
import {newRules} from './rules';
import type {BoardRules} from './rules';

/** How often the board asks for the opponent's move while waiting for it (the page used the same pace, task 17.2). */
export const CORRESPONDENCE_POLL_MS = 15_000;

/** The game's position with its moves: the main line replayed on the ordinary rules; null for a line that does not play. */
export function rulesOfCorrespondence(view: CorrespondenceGame): BoardRules | null {
    const rules = newRules(false);
    try {
        for (const uci of view.moves) rules.move(uciMove(uci, 'q'));
    } catch {
        return null;
    }
    return rules;
}

/**
 * Whether an answer about the game may replace the one on screen: another game always, the same one unless it is
 * older (fewer moves, or the same moves and still running while the screen already has the end). A poll sent before
 * the player's move and answered after it would otherwise take the move back from the board.
 */
export function newerCorrespondenceView(shown: CorrespondenceGame | null, next: CorrespondenceGame): boolean {
    if (!shown || shown.id !== next.id) return true;
    if (next.moves.length !== shown.moves.length) return next.moves.length > shown.moves.length;
    return !(shown.status === 'finished' && next.status === 'active');
}

/** The status line under the board: the result with the key of its reason, the spectator's note or whose move it is. */
export interface CorrespondenceStatus {
    key: MessageKey;
    /** The result for correspondence.result. */
    result?: string;
    /** The catalog key of the reason the game ended, when the catalog has one. */
    reasonKey?: MessageKey;
}

export function correspondenceStatus(view: CorrespondenceGame, hasReason: (key: MessageKey) => boolean): CorrespondenceStatus {
    if (view.status === 'finished') {
        const reason = `status.reasons.${view.termination}` as MessageKey;
        return {key: 'correspondence.result', result: view.result ?? '*',
            reasonKey: view.termination && hasReason(reason) ? reason : undefined};
    }
    if (view.my_color === null) return {key: 'correspondence.spectator'};
    return {key: view.my_turn ? 'correspondence.yourTurn' : 'correspondence.theirTurn'};
}
