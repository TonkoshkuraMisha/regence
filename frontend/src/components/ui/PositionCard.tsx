// --- FILE: frontend/src/components/ui/PositionCard.tsx ---
// Position card (owner request of 24.12.2026, docs/owner-decisions section 24): every exercise of the learning sections
// shows its position. It is a Card (ui/Card.tsx) with a mini diagram on the left (ui/MiniDiagram.tsx) and, beside it, the
// title, an optional short caption (also on a phone: "Setup 7 of 20" for a position dealt from a pool), the task (from a
// tablet up: on a phone the title and the diagram choose, the exercise page states the task) and a bottom row with the
// status badge and the action, drawn as a button. The badge is not beside the title, where it would
// squeeze the title into a narrow column. The whole card is one link (one tab stop, the whole area clickable), so the
// action is a label styled as a button inside it, not a second control. The texts come from the caller (the catalog keys
// of its section). A trainer's drill may mark squares on its diagram and have no kings (MiniDiagram's DiagramMarks); a
// drill whose task has no position shows its emblem in the diagram's place, and a position still loading leaves that
// place empty (DiagramSlot), so every card of a grid keeps one shape (task 48.31, step 7: the trainers list). PositionMedia
// is that diagram place alone, for a card that is not a link: the puzzle page's mode cards (puzzles/PuzzleModeCard.tsx);
// a position that does not draw gets the emblem (or the empty place) too, so a bad answer never collapses a card.

import {useMemo} from 'react';
import type {ReactNode} from 'react';
import {buttonClasses} from './Button';
import {Card} from './Card';
import {DiagramSlot, drawsPosition, MiniDiagram} from './MiniDiagram';
import type {DiagramMarks, DiagramOrientation} from './MiniDiagram';

/** The diagram's side in pixels: large enough to read the position, small enough for three cards in a row. */
export const POSITION_CARD_DIAGRAM_PX = 112;

/** An emblem in the diagram's place: as large as the place allows without crowding it. */
export const POSITION_CARD_EMBLEM_PX = 56;

interface PositionMediaProps {
    /** The position; without one the place shows `emblem`, or stays empty while the position loads. */
    fen?: string;
    /** A sign where there is no position to show (a Glyph). */
    emblem?: ReactNode;
    /** The side at the bottom: the side the player will play. */
    orientation?: DiagramOrientation;
    /** The squares the exercise's board marks, and a board without kings. */
    marks?: DiagramMarks;
}

/**
 * A card's diagram place: the position's mini diagram, else the emblem, else the place kept empty - also for a position
 * that does not draw, so a bad answer never collapses the card.
 */
export function PositionMedia({fen, emblem, orientation = 'white', marks}: PositionMediaProps) {
    const kingless = marks?.kingless ?? false;
    const drawn = useMemo(() => fen !== undefined && drawsPosition(fen, kingless), [fen, kingless]);
    return drawn && fen !== undefined
        ? <MiniDiagram fen={fen} size={POSITION_CARD_DIAGRAM_PX} orientation={orientation} {...marks}/>
        : <DiagramSlot size={POSITION_CARD_DIAGRAM_PX}>{emblem}</DiagramSlot>;
}

interface PositionCardProps {
    /** The position; without one the card shows `emblem` in the diagram's place, or that place empty while it loads. */
    fen?: string;
    /** A drill's sign where it has no position to show (a Glyph). */
    emblem?: ReactNode;
    /** The side at the bottom: the side the player will play. */
    orientation?: DiagramOrientation;
    /** The squares the exercise's board marks, and a board without kings. */
    marks?: DiagramMarks;
    title: ReactNode;
    /** A short line under the title, shown on a phone too: which of a pool's setups the diagram is. */
    caption?: ReactNode;
    /** The task or the goal, under the title (from a tablet up). */
    description?: ReactNode;
    to: string;
    /** The action's label: "Start", "Go through again". */
    action: ReactNode;
    /** A status badge (Badge): "Completed". */
    badge?: ReactNode;
    /** The title's heading level: 4 under a third-level subsection heading. */
    headingLevel?: 3 | 4;
    testId?: string;
}

/** A card with the position's diagram, its title and task, and an action label; the whole card links to the exercise. */
export function PositionCard({fen, emblem, orientation, marks, title, caption, description, to, action, badge, headingLevel,
                                 testId}: PositionCardProps) {
    return (
        <Card to={to} testId={testId} title={title} headingLevel={headingLevel}
              media={<PositionMedia fen={fen} emblem={emblem} orientation={orientation} marks={marks}/>}
              footer={<>{badge}<span className={buttonClasses('secondary', 'sm', 'ml-auto')} data-testid="position-card-action">{action}</span></>}>
            {caption && <p className="text-xs text-boxwood/70" data-testid="position-card-caption">{caption}</p>}
            {description && <p className="hidden sm:block text-sm text-boxwood/80 leading-snug">{description}</p>}
        </Card>
    );
}
