// What marks a square of the play board shows (task 48.13, step 43): the selected piece, the last move's shading, the
// squares of the set premoves, a legal target of the selected piece, the piece being dragged (drawn under the pointer
// instead) and the square the drag would drop it on. The last-move shading follows the board setting (config/boardPrefs.ts:
// 'highlight' | 'arrow' | 'both' - not with the arrow alone) and gives way to the selection and to a premove, whose own
// colours would mix with it. Pure: the board passes the state, the markup draws the marks.

export interface SquareMarkContext {
    selected: string | null;
    lastMove: { from: string; to: string } | null;
    lastMoveStyle: 'highlight' | 'arrow' | 'both';
    premoves: readonly { from: string; to: string }[];
    targets: ReadonlySet<string>;
    drag: { from: string; over?: string | null } | null;
}

export interface SquareMarks {
    selected: boolean;
    lastMoveShade: boolean;
    premove: boolean;
    target: boolean;
    dragged: boolean;
    dropTarget: boolean;
}

export function squareMarks(square: string, c: SquareMarkContext): SquareMarks {
    const selected = c.selected === square;
    const premove = c.premoves.some((p) => p.from === square || p.to === square);
    const onLastMove = Boolean(c.lastMove && (c.lastMove.from === square || c.lastMove.to === square));
    return {
        selected,
        lastMoveShade: onLastMove && c.lastMoveStyle !== 'arrow' && !selected && !premove,
        premove,
        target: c.targets.has(square),
        dragged: c.drag?.from === square,
        dropTarget: Boolean(c.drag && c.drag.over === square && c.drag.from !== square),
    };
}
