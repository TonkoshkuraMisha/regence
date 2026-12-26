// --- FILE: frontend/src/components/chessboard/BoardSpeech.tsx ---
// Board accessibility (task 26.3): MoveAnnouncer speaks the last move in words in a live region (aria-live), so a screen reader
// speaks every move, the player's and the opponent's; it stays mounted whatever the right column shows. PositionWords is the
// "Position in words" button with the setup as text; since 29.11 it is in the position tools ("..." under the move list).
// The words are in services/a11y/speech.ts. In blindfold play (blind) the position description is unavailable: it would reveal
// hidden pieces, while moves are announced, as they are spoken aloud in blindfold play anyway. The puzzle board mounts its own
// MoveAnnouncer under another test id (testId): after a game the result's coach cards put that board next to this one.

import {useState} from 'react';
import {Volume2} from 'lucide-react';
import {useI18n} from '../../i18n';
import {moveWords, positionWords} from '../../services/a11y/speech';
import type {BoardPiece, Translate, VerboseMove} from '../../services/a11y/speech';

/** The last move in words for screen readers; null means no moves yet. Invisible on screen. */
export function MoveAnnouncer({lastMove, testId = 'move-announcer'}: { lastMove: VerboseMove | null; testId?: string }) {
    const {t} = useI18n();
    return <p className="sr-only" aria-live="polite" data-testid={testId}>{lastMove ? moveWords(lastMove, t as Translate) : ''}</p>;
}

interface PositionWordsProps {
    /** Displayed position (chess.js board()). */
    board: (BoardPiece | null)[][];
    /** Blindfold play is on: do not show the position in words. */
    blind: boolean;
}

/** The "Position in words" toggle and the text of the displayed position. */
export function PositionWords({board, blind}: PositionWordsProps) {
    const {t} = useI18n();
    const [open, setOpen] = useState(false);
    return (
        <div className="w-full flex flex-col items-start gap-1 text-xs">
            <button type="button" onClick={() => setOpen((v) => !v)} disabled={blind} aria-expanded={open && !blind}
                    data-testid="describe-position"
                    className="flex items-center gap-1 text-amber-300/80 hover:text-amber-200 disabled:opacity-40 cursor-pointer disabled:cursor-default">
                <Volume2 size={13} aria-hidden/> {t(open && !blind ? 'a11y.describeHide' : 'a11y.describe')}
            </button>
            {open && !blind && (
                <p className="text-boxwood-light/90 leading-snug" data-testid="position-words">{positionWords(board, t as Translate)}</p>
            )}
        </div>
    );
}
