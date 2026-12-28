// --- FILE: frontend/src/components/trainers/BoardPuzzleGames.tsx ---
// Board puzzles (task 19.4): placements (queens, rooks, bishops, knights, domination) and the "Knight's tour".
// Its own N×N board, by clicks: works on a phone too. Conflicts and the hint are not shown by colour alone (task 49.6, colour
// blindness): a piece under attack carries a cross (VERDICT_GLYPH of ui/AnswerMark), the hinted square a dashed frame.
// Data: pure rules trainers/boardPuzzles.ts (tasks, checks, a hint by Warnsdorff's rule); found placement solutions
// are remembered in localStorage (SOLUTIONS_KEY); square colours - the board theme from config/boardAppearance.ts. Launched from TrainersPage.tsx.
// Layout: both are played on the main board (board/MainBoardLayout.tsx, task 48.40): the N×N board at the game's side, the
// task, the progress and the buttons on the right.

import {useMemo, useState} from 'react';
import {useI18n} from '../../i18n';
import {getSavedBoardThemeKey, boardThemeOf} from '../../config/boardAppearance';
import {
    CLOSED_TOUR_SCORE, OPEN_TOUR_SCORE, allQueenSolutions, conflicts, isClosedTour, isKnightMove, isSolved, isTour, key, knightMoves,
    placementPuzzle, solutionKey, tourSize, uncovered, warnsdorffHint,
} from '../../trainers/boardPuzzles';
import type {Cell, Piece} from '../../trainers/boardPuzzles';
import type {TrainerGameProps} from './trainerGame';
import {ReservedSlot} from '../ReservedSlot';
import {buttonClasses} from '../ui/Button';
import {framedSquaresStyle, squareGridIn} from '../ui/boardGeometry';
import {BOARD_ROOM_STYLE, useBoardRoom} from '../../hooks/useBoardRoom';
import {useDevicePixelRatio} from '../../hooks/useDevicePixelRatio';
import {VERDICT_GLYPH} from '../ui/AnswerMark';
import {MainBoardLayout} from '../board/MainBoardLayout';

/** Piece glyphs on the placement board. */
const GLYPH: Record<Piece, string> = {Q: '♛', R: '♜', B: '♝', N: '♞'};
/** File letters for the squares' data-cell attribute. */
const FILES = 'abcdefgh';
/** The board's border (border-2), CSS px; ui/boardGeometry.ts rounds it to whole device pixels. */
const GRID_BORDER_PX = 2;

/**
 * A size×size board of buttons. The square label and highlight come from render: bad - a conflict, dim - not covered,
 * hint - a hint, last - the current one. With sidePx it is the main board (task 48.40): that side, not its column's width.
 */
function Grid({size, render, onCell, sidePx}: {
    size: number; render: (cell: Cell) => { label?: string; tone?: 'bad' | 'dim' | 'hint' | 'last' }; onCell: (cell: Cell) => void;
    sidePx?: number;
}) {
    const theme = boardThemeOf(getSavedBoardThemeKey());
    const rows = Array.from({length: size}, (_, i) => size - 1 - i);
    // Squares of whole device pixels within the room (ui/boardGeometry.ts, hooks/useBoardRoom.ts), and as many equal rows
    // as columns: an implicit row took its height from its content, so a row with a piece stood taller than an empty one.
    const devicePixelRatio = useDevicePixelRatio();
    const [roomRef, roomPx] = useBoardRoom();
    const room = sidePx ?? roomPx;
    const squares = room === null ? null : squareGridIn(room, devicePixelRatio, GRID_BORDER_PX, size);
    const tracks = `repeat(${size}, minmax(0, 1fr))`;
    return (
        <div ref={roomRef} className={sidePx === undefined ? 'w-full max-w-[460px]' : 'w-full'} style={BOARD_ROOM_STYLE}>
        <div className={`grid rounded overflow-hidden border-2 border-black/60 select-none ${squares ? '' : 'w-full aspect-square'}`}
             style={{gridTemplateColumns: tracks, gridTemplateRows: tracks,
                 ...(squares ? framedSquaresStyle(squares) : {})}}
             data-testid="puzzle-grid">
            {rows.flatMap((y) => Array.from({length: size}, (_, x) => {
                const cell: Cell = [x, y];
                const {label, tone} = render(cell);
                const dark = (x + y) % 2 === 0;
                const overlay = tone === 'bad' ? 'bg-rose-500/55' : tone === 'dim' ? 'bg-sky-500/30' : tone === 'hint' ? 'bg-emerald-400/60'
                    : tone === 'last' ? 'bg-amber-300/45' : '';
                return (
                    <button key={key(cell)} type="button" data-cell={`${FILES[x]}${y + 1}`} onClick={() => onCell(cell)}
                            className="relative flex items-center justify-center cursor-pointer text-[min(6vw,2rem)] font-bold leading-none"
                            style={{backgroundColor: dark ? theme.dark : theme.light}}>
                        {overlay && <span className={`absolute inset-0 ${overlay} ${tone === 'hint' ? 'border-2 border-dashed border-acacia-dark/80' : ''}`}/>}
                        {label && <span className="relative text-acacia-dark drop-shadow-[0_1px_0_rgba(255,255,255,0.6)]">{label}</span>}
                        {tone === 'bad' && (
                            <span aria-hidden="true" data-testid="cell-mark-bad"
                                  className="absolute top-0.5 right-0.5 w-5 h-5 rounded-full bg-rose-700 text-white text-[12px] leading-5 text-center font-bold">
                                {VERDICT_GLYPH.wrong}
                            </span>
                        )}
                    </button>
                );
            }))}
        </div>
        </div>
    );
}

/** localStorage key of found placement solutions of id (a list of solution keys); only in this browser. */
const SOLUTIONS_KEY = (id: string) => `regence_placement_solutions_${id}`;

/** Previously found placement solutions; unavailable storage - an empty list. */
function readSolutions(id: string): string[] {
    try {
        return JSON.parse(localStorage.getItem(SOLUTIONS_KEY(id)) ?? '[]') as string[];
    } catch {
        return [];
    }
}

/**
 * Placement of count pieces: not attacking each other (independent) or so as to cover all squares (dominate). Score - 100 minus 10
 * per mistake, at least 10. For queens the number of all solutions is shown.
 */
export function PlacementGame({level, onFinish}: TrainerGameProps) {
    const {t} = useI18n();
    const puzzle = placementPuzzle(level);
    const [cells, setCells] = useState<Cell[]>([]);
    const [mistakes, setMistakes] = useState(0);
    const [found, setFound] = useState<string[]>(() => readSolutions(puzzle.id));
    const total = useMemo(() => (puzzle.piece === 'Q' && puzzle.goal === 'independent' ? allQueenSolutions(puzzle.size).length : null), [puzzle]);
    const bad = conflicts(puzzle.piece, cells, puzzle.size);
    const open = puzzle.goal === 'dominate' ? new Set(uncovered(puzzle.piece, cells, puzzle.size).map(key)) : new Set<string>();

    const toggle = (cell: Cell) => {
        const k = key(cell);
        if (cells.some((c) => key(c) === k)) {
            setCells(cells.filter((c) => key(c) !== k));
            return;
        }
        if (cells.length >= puzzle.count) return;
        const next = [...cells, cell];
        let nextMistakes = mistakes;
        if (puzzle.goal === 'independent' && conflicts(puzzle.piece, next, puzzle.size).has(k)) setMistakes((nextMistakes = mistakes + 1));
        setCells(next);
        if (isSolved(puzzle, next)) {
            const solution = solutionKey(next);
            const all = found.includes(solution) ? found : [...found, solution];
            setFound(all);
            try {
                localStorage.setItem(SOLUTIONS_KEY(puzzle.id), JSON.stringify(all));
            } catch {
                // without storage the counter lives until reload
            }
            onFinish(Math.max(10, 100 - nextMistakes * 10), nextMistakes);
        }
    };

    return (
        <MainBoardLayout
            testId="placement-game"
            orientation="white"
            players="sides"
            board={(sidePx) => (
                <Grid size={puzzle.size} sidePx={sidePx} onCell={toggle} render={(cell) => {
                    const k = key(cell);
                    const placed = cells.some((c) => key(c) === k);
                    return {label: placed ? GLYPH[puzzle.piece] : undefined, tone: placed && bad.has(k) ? 'bad' : !placed && open.has(k) ? 'dim' : undefined};
                }}/>
            )}
            left={null}
            right={(
                <div className="flex flex-col gap-3 items-start">
                    <p className="font-bold text-amber-200">{t(`trainers.boardPuzzles.puzzles.${puzzle.id}` as never)}</p>
                    <ReservedSlot lines={2}>
                        <p className="text-sm" data-testid="placement-status">
                            {t('trainers.boardPuzzles.placed', {n: cells.length, total: puzzle.count})}
                            {bad.size > 0 && <span className="text-rose-300"> · {t('trainers.boardPuzzles.conflict')}</span>}
                            {puzzle.goal === 'dominate' && <span> · {t('trainers.boardPuzzles.uncovered', {n: open.size})}</span>}
                        </p>
                    </ReservedSlot>
                    {total !== null && (
                        <p className="text-sm text-boxwood/80" data-testid="placement-found">{t('trainers.boardPuzzles.found', {n: found.length, total})}</p>
                    )}
                    <button type="button" onClick={() => setCells([])} className="text-sm text-amber-400 hover:underline">{t('trainers.boardPuzzles.clear')}</button>
                </div>
            )}
        />
    );
}

/**
 * Knight's tour of the board tourSize(level): score - CLOSED_TOUR_SCORE (closed) or OPEN_TOUR_SCORE minus 5 per hint, at most 90.
 * An illegal move is a mistake, the move is not accepted.
 */
export function KnightTourGame({level, onFinish}: TrainerGameProps) {
    const {t} = useI18n();
    const size = tourSize(level);
    const [path, setPath] = useState<Cell[]>([]);
    const [hints, setHints] = useState(0);
    const [hint, setHint] = useState<Cell | null>(null);
    const [mistakes, setMistakes] = useState(0);
    const order = useMemo(() => new Map(path.map((c, i) => [key(c), i + 1])), [path]);
    const visited = new Set(path.map(key));
    const stuck = path.length > 0 && path.length < size * size && knightMoves(path[path.length - 1], size, visited).length === 0;

    const step = (cell: Cell) => {
        if (path.length > 0 && (!isKnightMove(path[path.length - 1], cell) || visited.has(key(cell)))) {
            setMistakes((m) => m + 1);
            return;
        }
        const next = [...path, cell];
        setPath(next);
        setHint(null);
        if (isTour(next, size)) {
            const base = isClosedTour(next, size) ? CLOSED_TOUR_SCORE : OPEN_TOUR_SCORE;
            onFinish(base - Math.min(90, hints * 5), mistakes);
        }
    };

    return (
        <MainBoardLayout
            testId="tour-game"
            orientation="white"
            players="sides"
            board={(sidePx) => (
                <Grid size={size} sidePx={sidePx} onCell={step} render={(cell) => {
                    const n = order.get(key(cell));
                    const isLast = path.length > 0 && key(path[path.length - 1]) === key(cell);
                    return {label: n ? (isLast ? '♞' : String(n)) : undefined, tone: hint && key(hint) === key(cell) ? 'hint' : isLast ? 'last' : undefined};
                }}/>
            )}
            left={null}
            right={(
                <div className="flex flex-col gap-3 items-start">
                    <ReservedSlot lines={2}>
                        <p className="text-sm" data-testid="tour-status">
                            {path.length === 0 ? t('trainers.boardPuzzles.tourStart') : t('trainers.boardPuzzles.tourProgress', {n: path.length, total: size * size})}
                            {stuck && <span className="text-rose-300" data-testid="tour-stuck"> · {t('trainers.boardPuzzles.stuck')}</span>}
                        </p>
                    </ReservedSlot>
                    <div className="flex gap-2">
                        <button type="button" disabled={path.length === 0 || stuck} data-testid="tour-hint"
                                onClick={() => {
                                    setHint(warnsdorffHint(path, size));
                                    setHints((h) => h + 1);
                                }}
                                className={buttonClasses('secondary', 'md')}>{t('trainers.boardPuzzles.hint')}</button>
                        <button type="button" disabled={path.length === 0} data-testid="tour-undo" onClick={() => setPath(path.slice(0, -1))}
                                className={buttonClasses('secondary', 'md')}>{t('trainers.boardPuzzles.undo')}</button>
                    </div>
                    <p className="text-xs text-boxwood/70">{t('trainers.boardPuzzles.tourRule')}</p>
                </div>
            )}
        />
    );
}
