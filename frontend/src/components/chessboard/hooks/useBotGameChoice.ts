// --- FILE: frontend/src/components/chessboard/hooks/useBotGameChoice.ts ---
// What the player chose in the "New game" window for a game with a bot (task 48.13, step 106 - moved out of
// Chessboard.tsx unchanged): the variant (task 48.35: Chess960 starts from a setup the server draws), the Fischer setup
// number the player typed (empty - a random one, services/chess960.newSetupPath), whether the game starts from the
// position standing on the free board, and the handicap (task 21.1). Nothing is saved: the choices last while the page is
// open. useBotGameStarts reads them when a game starts; the board sets the variant for the Chess960 menu intent and marks
// "from this position" after a FEN is loaded. The handicap of the game in progress (a rematch, the hourglass clock) is the
// board's own state, not a choice.

import {useState} from 'react';
import type {OddsChoice} from '../odds';
import type {GameVariant} from '../VariantPicker';

/** No handicap, and the opponent would be the one to give it: the window's first choice. */
export const NO_BOT_ODDS: OddsChoice = {kind: 'none', giver: 'opponent'};

/** The choices of the "New game" window for a bot game and their setters. */
export function useBotGameChoice() {
    const [botVariant, setBotVariant] = useState<GameVariant>('standard');
    const [botSetupNumber, setBotSetupNumber] = useState('');
    const [startFromPosition, setStartFromPosition] = useState(false);
    const [oddsChoice, setOddsChoice] = useState<OddsChoice>(NO_BOT_ODDS);
    return {
        botVariant, setBotVariant, botSetupNumber, setBotSetupNumber, startFromPosition, setStartFromPosition,
        oddsChoice, setOddsChoice,
    };
}
