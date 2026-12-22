// --- FILE: frontend/src/components/chessboard/SquareCoordinates.tsx ---
// The coordinates written on the board's edge squares (task 48.13, step 44: one for the play board and the game viewer,
// which had a copy each): the rank on each square of the left file, the file on each square of the bottom rank, as drawn
// for the orientation (boardAxes). The colour is the board theme's coordinate colour for the square's shade
// (config/boardAppearance.ts, coordLight / coordDark).

import type {BoardTheme} from '../../config/boardAppearance';

export interface SquareCoordinatesProps {
    file: string;
    rank: string;
    /** The files and ranks in drawing order (boardAxes). */
    files: readonly string[];
    ranks: readonly string[];
    isDark: boolean;
    theme: BoardTheme;
}

const LABEL_CLASS = 'absolute text-xs font-sans font-bold opacity-90 z-20 pointer-events-none leading-none';

export function SquareCoordinates({file, rank, files, ranks, isDark, theme}: SquareCoordinatesProps) {
    const color = isDark ? theme.coordDark : theme.coordLight;
    return (
        <>
            {file === files[0] && (
                <span style={{color}} className={`${LABEL_CLASS} top-0.5 left-1`}>{rank}</span>
            )}
            {rank === ranks[ranks.length - 1] && (
                <span style={{color}} className={`${LABEL_CLASS} bottom-0.5 right-1`}>{file}</span>
            )}
        </>
    );
}
