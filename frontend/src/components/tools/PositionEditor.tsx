// --- FILE: frontend/src/components/tools/PositionEditor.tsx ---
// Position editor (task 16.4): placing pieces by click (the selected palette piece or an eraser), side to move,
// castling rights (those unavailable for the placement are disabled), validity check by the rules (chess.js).
// No network: the result is a FEN which the parent receives via onUse. Used in ToolsPage.tsx (the editor tab)
// and in the memory trainer (trainers/MemoryGames.tsx takes fenOf to show the player's placement).
// Layout: the editor is the main board (board/MainBoardLayout.tsx, task 48.40).

import {useMemo, useState} from 'react';
import {Chess} from 'chess.js';
import {Eraser} from 'lucide-react';
import {useI18n} from '../../i18n';
import {otherColor, validateFen} from '../chessboard/boardUtils';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {MainBoardLayout} from '../board/MainBoardLayout';
import {STANDARD_FEN} from '../../services/pgnExport';
import {buttonClasses} from '../ui/Button';

// Palette: white pieces (uppercase) and black pieces (lowercase) in FEN notation; brush 'x' is the eraser.
const PIECES = ['K', 'Q', 'R', 'B', 'N', 'P', 'k', 'q', 'r', 'b', 'n', 'p'] as const;
// Piece glyphs for the palette buttons (no player-facing text here).
const GLYPHS: Record<string, string> = {K: '♔', Q: '♕', R: '♖', B: '♗', N: '♘', P: '♙', k: '♚', q: '♛', r: '♜', b: '♝', n: '♞', p: '♟'};
// The four castling rights: on which squares the king and rook must stand for the right to be enabled.
const CASTLING = [
    {flag: 'K', king: 'e1', rook: 'h1', piece: 'K', rookPiece: 'R'},
    {flag: 'Q', king: 'e1', rook: 'a1', piece: 'K', rookPiece: 'R'},
    {flag: 'k', king: 'e8', rook: 'h8', piece: 'k', rookPiece: 'r'},
    {flag: 'q', king: 'e8', rook: 'a8', piece: 'k', rookPiece: 'r'},
] as const;

// Placement: square ("e4") -> piece in FEN notation.
type Placement = Record<string, string>;

/** Placement from the first part of a FEN. */
export function placementOf(fen: string): Placement {
    const result: Placement = {};
    fen.split(' ')[0].split('/').forEach((row, i) => {
        let file = 0;
        for (const ch of row) {
            if (/\d/.test(ch)) file += Number(ch);
            else result[`${String.fromCharCode(97 + file++)}${8 - i}`] = ch;
        }
    });
    return result;
}

/** FEN from a placement: castling rights remain only those possible by king and rook position; no en passant. */
export function fenOf(placement: Placement, turn: 'w' | 'b', castling: string): string {
    const rows: string[] = [];
    for (let rank = 8; rank >= 1; rank--) {
        let row = '';
        let empty = 0;
        for (let file = 0; file < 8; file++) {
            const piece = placement[`${String.fromCharCode(97 + file)}${rank}`];
            if (piece) {
                row += (empty || '') + piece;
                empty = 0;
            } else {
                empty++;
            }
        }
        rows.push(row + (empty || ''));
    }
    const rights = CASTLING.filter((c) => castling.includes(c.flag) && placement[c.king] === c.piece && placement[c.rook] === c.rookPiece)
        .map((c) => c.flag).join('');
    return `${rows.join('/')} ${turn} ${rights || '-'} - 0 1`;
}

/** Position error (catalogue key) or null: kings, pawns on the edge ranks, check against the side not to move. */
export function positionProblem(placement: Placement, fen: string): string | null {
    const pieces = Object.entries(placement);
    if (pieces.filter(([, p]) => p === 'K').length !== 1 || pieces.filter(([, p]) => p === 'k').length !== 1) return 'tools.editor.needKings';
    if (pieces.some(([square, p]) => (p === 'P' || p === 'p') && (square[1] === '1' || square[1] === '8'))) return 'tools.editor.pawnsOnEdge';
    try {
        const game = new Chess(fen);
        const flipped = new Chess(fen.replace(/ [wb] /, (m) => (m === ' w ' ? ' b ' : ' w ')), {skipValidation: true});
        if (flipped.inCheck()) return 'tools.editor.opponentInCheck';
        if (game.isGameOver()) return 'tools.editor.gameOver';
    } catch {
        return 'tools.editor.invalid';
    }
    return null;
}

// initialFen - where to start (the board's current position); onUse - receive the ready FEN, called only for a valid position.
interface Props {
    initialFen: string;
    onUse: (fen: string) => void;
}

/** Editor: canvas board, palette, side to move, castling rights and the positionProblem verdict. */
export function PositionEditor({initialFen, onUse}: Props) {
    const {t} = useI18n();
    const [placement, setPlacement] = useState<Placement>(() => placementOf(initialFen));
    const [turn, setTurn] = useState<'w' | 'b'>(initialFen.split(' ')[1] === 'b' ? 'b' : 'w');
    const [castling, setCastling] = useState(initialFen.split(' ')[2] ?? 'KQkq');
    const [brush, setBrush] = useState<string>('P');
    const [orientation, setOrientation] = useState<'white' | 'black'>('white');

    const fen = useMemo(() => fenOf(placement, turn, castling), [placement, turn, castling]);
    const problem = positionProblem(placement, fen);

    const place = (square: string) => setPlacement((current) => {
        const next = {...current};
        if (brush === 'x' || next[square] === brush) delete next[square];
        else next[square] = brush;
        return next;
    });
    const toggleCastle = (flag: string) => setCastling((c) => (c.includes(flag) ? c.replace(flag, '') : c + flag));
    const load = (source: string) => {
        setPlacement(placementOf(source));
        setTurn(source.split(' ')[1] === 'b' ? 'b' : 'w');
        setCastling(source.split(' ')[2] ?? '-');
    };

    return (
        <MainBoardLayout
            testId="position-editor"
            orientation={orientation}
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={fen} orientation={orientation} interactive onMove={() => undefined} onSquare={place}/>
            )}
            left={(
                null
            )}
            right={(
                <div className="min-w-0 text-boxwood-light flex-1 flex flex-col gap-3 text-sm min-w-0">
                    <div className="grid grid-cols-7 gap-1" role="radiogroup" aria-label={t('tools.editor.palette')}>
                        {PIECES.map((p) => (
                            <button key={p} type="button" role="radio" aria-checked={brush === p} onClick={() => setBrush(p)}
                                    data-testid={`brush-${p}`} aria-label={p}
                                    className={`text-2xl leading-none py-1 rounded border ${brush === p ? 'bg-amber-700 border-amber-300' : 'bg-black/30 border-amber-900/50'}`}>
                                {GLYPHS[p]}
                            </button>
                        ))}
                        <button type="button" role="radio" aria-checked={brush === 'x'} onClick={() => setBrush('x')} data-testid="brush-erase"
                                aria-label={t('tools.editor.erase')}
                                className={`flex items-center justify-center rounded border ${brush === 'x' ? 'bg-amber-700 border-amber-300' : 'bg-black/30 border-amber-900/50'}`}>
                            <Eraser size={18}/>
                        </button>
                    </div>
                    <div className="flex flex-wrap gap-2">
                        <button type="button" onClick={() => load(STANDARD_FEN)} className={buttonClasses('secondary', 'sm')}>{t('tools.editor.start')}</button>
                        <button type="button" onClick={() => setPlacement({})} data-testid="editor-clear" className={buttonClasses('secondary', 'sm')}>{t('tools.editor.clear')}</button>
                        <button type="button" onClick={() => setOrientation(otherColor)} className={buttonClasses('secondary', 'sm')}>{t('common.flipBoard')}</button>
                    </div>
                    <fieldset className="flex gap-3 items-center">
                        <legend className="sr-only">{t('tools.editor.turn')}</legend>
                        <span>{t('tools.editor.turn')}:</span>
                        {(['w', 'b'] as const).map((side) => (
                            <label key={side} className="flex items-center gap-1">
                                <input type="radio" name="turn" checked={turn === side} onChange={() => setTurn(side)} data-testid={`turn-${side}`}/>
                                {t(side === 'w' ? 'tools.editor.white' : 'tools.editor.black')}
                            </label>
                        ))}
                    </fieldset>
                    <div className="flex flex-wrap gap-3 items-center">
                        <span>{t('tools.editor.castling')}:</span>
                        {CASTLING.map((c) => {
                            const possible = placement[c.king] === c.piece && placement[c.rook] === c.rookPiece;
                            return (
                                <label key={c.flag} className={`flex items-center gap-1 ${possible ? '' : 'opacity-40'}`}>
                                    <input type="checkbox" disabled={!possible} checked={possible && castling.includes(c.flag)}
                                           onChange={() => toggleCastle(c.flag)}/>
                                    {t(`tools.editor.castle.${c.flag === c.flag.toUpperCase() ? 'white' : 'black'}${c.flag.toLowerCase() === 'k' ? 'Short' : 'Long'}`)}
                                </label>
                            );
                        })}
                    </div>
                    <code className="block bg-black/40 rounded p-2 break-all text-xs" data-testid="editor-fen">{fen}</code>
                    {problem
                        ? <p className="text-rose-300" role="alert" data-testid="editor-problem">{t(problem as never)}</p>
                        : <p className="text-emerald-300" data-testid="editor-ok">{t('tools.editor.valid')}</p>}
                    <button type="button" disabled={Boolean(problem) || validateFen(fen) !== null} onClick={() => onUse(fen)}
                            data-testid="editor-use"
                            className={buttonClasses('primary', 'lg', 'self-start')}>
                        {t('tools.editor.use')}
                    </button>
                </div>
            )}
        />
    );
}
