// --- FILE: frontend/src/components/ui/PositionCard.tsx ---
// Position card (owner request of 24.12.2026, docs/owner-decisions section 24): every exercise of the learning sections
// shows its position. It is a Card (ui/Card.tsx) with a mini diagram on the left (ui/MiniDiagram.tsx) and, beside it, the
// title, an optional short caption (also on a phone: "Setup 7 of 20" for a position dealt from a pool), the task (from a
// tablet up: on a phone the title and the diagram choose, the exercise page states the task) and a bottom row with the
// status badge and the action, drawn as a button. The badge is not beside the title, where it would
// squeeze the title into a narrow column. The whole card is one link (one tab stop, the whole area clickable), so the
// action is a label styled as a button inside it, not a second control. The texts come from the caller (the catalog keys
// of its section).

import type {ReactNode} from 'react';
import {buttonClasses} from './Button';
import {Card} from './Card';
import {MiniDiagram} from './MiniDiagram';
import type {DiagramOrientation} from './MiniDiagram';

/** The diagram's side in pixels: large enough to read the position, small enough for three cards in a row. */
export const POSITION_CARD_DIAGRAM_PX = 112;

interface PositionCardProps {
    fen: string;
    /** The side at the bottom: the side the player will play. */
    orientation?: DiagramOrientation;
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
export function PositionCard({fen, orientation = 'white', title, caption, description, to, action, badge, headingLevel, testId}: PositionCardProps) {
    return (
        <Card to={to} testId={testId} title={title} headingLevel={headingLevel}
              media={<MiniDiagram fen={fen} size={POSITION_CARD_DIAGRAM_PX} orientation={orientation}/>}
              footer={<>{badge}<span className={buttonClasses('secondary', 'sm', 'ml-auto')} data-testid="position-card-action">{action}</span></>}>
            {caption && <p className="text-xs text-boxwood/70" data-testid="position-card-caption">{caption}</p>}
            {description && <p className="hidden sm:block text-sm text-boxwood/80 leading-snug">{description}</p>}
        </Card>
    );
}
