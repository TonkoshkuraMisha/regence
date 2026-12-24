// --- FILE: frontend/src/components/ui/MiniDiagram.tsx ---
// Mini diagram (shared design components; docs/ARCHITECTURE.md#regence-shared-design-components): a position drawn without
// interaction, on the player's own board theme and piece set (config/boardAppearance.ts, kept in localStorage). An invalid
// FEN draws nothing at all, never an empty board. orientation "black" turns the board, so a preview shows the position from
// the side the player will play (an exercise for Black). The grid has eight equal rows as well as eight columns
// (grid-rows-8): an implicit row takes its height from its content, so an empty rank shrank under the ranks with pieces -
// on every diagram since the first one (task 30.1), until task 48.31 put many side by side. Every square spans the same
// whole number of device pixels of the screen it is on, and so does the frame (ui/diagramGeometry.ts with the ratio of
// hooks/useDevicePixelRatio.ts): at a fractional size the browser painted neighbouring squares up to two pixels apart
// (owner, 24.12.2026, at 125 %). Used by attachment cards (social/AttachmentCard.tsx), simul boards
// (simuls/SimulPage.tsx), the Watch page (watch/WatchPage.tsx) and position cards (ui/PositionCard.tsx).

import {useMemo} from 'react';
import {Chess} from 'chess.js';
import {boardThemeOf, getPieceSvgUrl, getSavedBoardThemeKey, getSavedPieceSetKey} from '../../config/boardAppearance';
import {useDevicePixelRatio} from '../../hooks/useDevicePixelRatio';
import {diagramGeometry} from './diagramGeometry';

/** The side at the bottom of the diagram. */
export type DiagramOrientation = 'white' | 'black';

interface MiniDiagramProps {
    fen: string;
    /** The side of the squares in CSS px, rounded down to whole device pixels; the frame is drawn around them. */
    size?: number;
    orientation?: DiagramOrientation;
}

/** Position diagram without interaction; an invalid FEN gives no empty board at all. */
export function MiniDiagram({fen, size = 160, orientation = 'white'}: MiniDiagramProps) {
    const ratio = useDevicePixelRatio();
    const board = useMemo(() => {
        try {
            // board() is a fresh array of rows from the 8th rank down: turned in place for Black's side.
            const rows = new Chess(fen).board();
            return orientation === 'black' ? rows.reverse().map((row) => row.reverse()) : rows;
        } catch {
            return null;
        }
    }, [fen, orientation]);
    if (!board) return null;
    const theme = boardThemeOf(getSavedBoardThemeKey());
    const pieces = getSavedPieceSetKey();
    const {side, frame} = diagramGeometry(size, ratio);
    return (
        <div className="grid grid-cols-8 grid-rows-8 box-content rounded-sm overflow-hidden border-black/60"
             style={{width: side, height: side, borderWidth: frame}}
             data-testid="mini-diagram" data-orientation={orientation}>
            {/* The corner squares are light from either side (a8 and h1), so the colour follows the drawn row and column. */}
            {board.flatMap((row, r) => row.map((piece, f) => (
                <div key={`${r}${f}`} className="flex items-center justify-center"
                     style={{backgroundColor: (r + f) % 2 === 1 ? theme.dark : theme.light}}>
                    {piece && <img loading="lazy" decoding="async" src={getPieceSvgUrl(pieces, piece.color, piece.type)} alt="" draggable={false} className="w-[88%] h-[88%]"/>}
                </div>
            )))}
        </div>
    );
}
