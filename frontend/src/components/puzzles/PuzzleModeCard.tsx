// --- FILE: frontend/src/components/puzzles/PuzzleModeCard.tsx ---
// A puzzle mode's card on the puzzle page before the first puzzle (task 48.31, step 8; owner decision of 24.12.2026,
// docs/owner-decisions section 24: every item of a learning section is a card with its position and a labelled button).
// On the left is the diagram place (ui/PositionCard.tsx PositionMedia): a position the mode really serves, from the side that
// solves it - the daily puzzle, the showcase of a technique, a generator exercise new on every visit, a defence drill, the
// player's next mistake (sent by the server, /puzzles/previews, src/services/puzzle_previews.py) - or the mode's glyph as its
// emblem where every choice of a puzzle starts an attempt ("By rating", "Timed") or no position came. While the positions
// load, a previewed mode keeps the place empty instead of flashing its emblem. Beside it: the mode's name, what it is and
// the action. A card chooses the mode (its title is the button, stretched over the card: ui/Card.tsx), so its action is a
// label styled as a button inside it, not a second control, named by what choosing does (puzzleModes.ts MODE_ACTIONS:
// "Start" serves a puzzle at once, "Open" opens the mode's own panel or page first). The chosen card is the hero and no
// longer clickable; it holds the page's real start button for the modes started with one. Texts: puzzles.modes.*,
// puzzles.modeInfo.*, puzzles.start / puzzles.open.

import type {ReactNode} from 'react';
import {useI18n} from '../../i18n';
import type {CardPosition} from '../../services/puzzles';
import {Card, Glyph, POSITION_CARD_EMBLEM_PX, PositionMedia} from '../ui';
import {buttonClasses} from '../ui/Button';
import {MODE_ACTIONS, MODE_GLYPHS, PREVIEWED_MODES} from './puzzleModes';
import type {Mode} from './puzzleModes';

interface PuzzleModeCardProps {
    mode: Mode;
    /** The chosen mode: the hero card, not clickable. */
    current: boolean;
    /** The mode's position; undefined when it has none (or none came) - then its emblem. */
    preview?: CardPosition;
    /** The positions are still loading: a previewed mode keeps its diagram place empty. */
    loading: boolean;
    onChoose: (mode: Mode) => void;
    /** The chosen card's real start button (the modes started with one). */
    startButton?: ReactNode;
}

/** A mode's card: its position or emblem, name, explanation and action (see the file header). */
export function PuzzleModeCard({mode, current, preview, loading, onChoose, startButton}: PuzzleModeCardProps) {
    const {t} = useI18n();
    const waiting = loading && PREVIEWED_MODES.has(mode);
    const emblem = waiting ? undefined : <Glyph name={MODE_GLYPHS[mode]} size={POSITION_CARD_EMBLEM_PX}/>;
    return (
        <Card variant={current ? 'hero' : 'default'} testId={`puzzle-mode-${mode}`}
              media={<PositionMedia fen={preview?.fen} orientation={preview?.color} emblem={emblem}/>}
              title={t(`puzzles.modes.${mode}`)} description={t(`puzzles.modeInfo.${mode}`)}
              onClick={current ? undefined : () => onChoose(mode)}
              footer={current
                  ? startButton
                  : <span className={buttonClasses('secondary', 'sm')} data-testid="puzzle-mode-action">
                        {t(MODE_ACTIONS[mode] === 'start' ? 'puzzles.start' : 'puzzles.open')}
                    </span>}/>
    );
}
