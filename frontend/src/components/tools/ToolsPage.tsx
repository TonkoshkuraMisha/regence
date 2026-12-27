// --- FILE: frontend/src/components/tools/ToolsPage.tsx ---
// "Tools" (/tools, tasks 16.2 and 16.4): a board with a move line and an openings reference, position editor, FEN and
// PGN import, line export to PGN, "Find mate" (engine, fair-play rule) and a jump to analysis / a game with a bot from
// this position on the main board (task 9.6: the free board accepts a position via location.state.analyzeFen).
// Data: mate search - services/tools.ts (POST /analysis/find-mate), reference - OpeningExplorer, "To repertoire" -
// repertoire/AddToRepertoire.tsx; line rules are computed by chess.js on the client. Route - App.tsx.
// Layout: the board and the editor are the main board (board/MainBoardLayout.tsx, task 48.40); the text import is a
// page.

import {useMemo, useState} from 'react';
import {useNavigate} from 'react-router-dom';
import {Chess} from 'chess.js';
import {Download, RotateCcw, Search, Undo2, Wrench} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {buildPgn, downloadText, STANDARD_FEN} from '../../services/pgnExport';
import {findMate} from '../../services/tools';
import {numberedMoves} from '../../services/moveNumbers';
import type {MateResult} from '../../services/tools';
import {otherColor, validateFen} from '../chessboard/boardUtils';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {MainBoardColumn, MainBoardLayout} from '../board/MainBoardLayout';
import {OpeningExplorer} from '../OpeningExplorer';
import {AddToRepertoire} from '../repertoire/AddToRepertoire';
import {PositionEditor} from './PositionEditor';
import {buttonClasses} from '../ui/Button';
import {moveUci, uciMove, uciSquares} from '../../services/uci';

// Page tabs: board with a line, position editor, import.
type Tab = 'board' | 'editor' | 'import';

/** Position and moves from text: first as FEN, then as PGN (with a FEN header or from the start position). */
export function parseImport(text: string): { fen: string; moves: string[] } | null {
    const source = text.trim();
    if (!source) return null;
    if (!source.includes('[') && !/\d\./.test(source) && validateFen(source) === null) return {fen: source, moves: []};
    const game = new Chess();
    try {
        game.loadPgn(source);
    } catch {
        return null;
    }
    const history = game.history({verbose: true});
    const fen = history.length ? history[0].before : game.fen();
    return {fen, moves: history.map(moveUci)};
}

/**
 * Tools page. A line is a start FEN (baseFen) plus UCI moves (moves); any change of the line resets the
 * found mate. The openings reference is available only from the standard start position.
 */
export function ToolsPage() {
    const {t} = useI18n();
    const navigate = useNavigate();
    const [tab, setTab] = useState<Tab>('board');
    const [baseFen, setBaseFen] = useState(STANDARD_FEN);
    const [moves, setMoves] = useState<string[]>([]);
    const [orientation, setOrientation] = useState<'white' | 'black'>('white');
    const [importText, setImportText] = useState('');
    const [importError, setImportError] = useState(false);
    const [mateDepth, setMateDepth] = useState(3);
    const [mate, setMate] = useState<MateResult | null>(null);
    const [mateError, setMateError] = useState<UiMessage | null>(null);
    const [searching, setSearching] = useState(false);

    const position = useMemo(() => {
        const game = new Chess(baseFen);
        let last: { from: string; to: string } | null = null;
        const sans: string[] = [];
        for (const uci of moves) {
            const move = game.move(uciMove(uci));
            last = {from: move.from, to: move.to};
            sans.push(move.san);
        }
        return {fen: game.fen(), last, sans};
    }, [baseFen, moves]);

    const standard = baseFen === STANDARD_FEN;
    const line = numberedMoves(position.sans, baseFen).join(' ');

    const play = (uci: string) => {
        setMoves((list) => [...list, uci]);
        setMate(null);
    };
    const setLine = (fen: string, list: string[]) => {
        setBaseFen(fen);
        setMoves(list);
        setMate(null);
        setTab('board');
    };

    const doImport = () => {
        const parsed = parseImport(importText);
        setImportError(parsed === null);
        if (parsed) setLine(parsed.fen, parsed.moves);
    };

    const searchMate = async () => {
        setSearching(true);
        setMateError(null);
        setMate(null);
        try {
            setMate(await findMate(position.fen, mateDepth));
        } catch (err) {
            setMateError(errorMessage(err, 'common.networkError'));
        } finally {
            setSearching(false);
        }
    };

    const exportPgn = () => downloadText('regence-line.pgn', buildPgn({
        headers: {Site: 'Regence'}, startFen: baseFen, moves: position.sans.map((san) => ({san})),
    }));

    const heading = (
        <>
            <header className="flex items-center gap-2">
                <Wrench className="text-amber-400"/>
                <h1 className="text-2xl font-bold text-amber-200">{t('tools.title')}</h1>
            </header>
            <div className="flex gap-1.5" role="tablist">
                {(['board', 'editor', 'import'] as const).map((key) => (
                    <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
                            data-testid={`tools-tab-${key}`}
                            className={`px-3 py-1.5 rounded text-sm border ${tab === key ? 'bg-amber-800 border-amber-400 text-white' : 'bg-black/30 border-amber-900/50 hover:border-amber-600'}`}>
                        {t(`tools.tabs.${key}`)}
                    </button>
                ))}
            </div>
        </>
    );

    // The board and the editor are the main board, as a game is (task 48.40): the tools' title and tabs head the shell's
    // left column; the import of a text has no board and stays a page.
    if (tab !== 'import') {
        return (
            <div className="contents" data-testid="tools-page">
                <MainBoardColumn content={<div className="flex flex-col gap-4 text-boxwood-light">{heading}</div>}>
                    {tab === 'editor' ? <PositionEditor initialFen={position.fen} onUse={(fen) => setLine(fen, [])}/> : (
                        <MainBoardLayout
                            testId="tools-board"
                            orientation={orientation}
                            board={(sidePx) => (
                                <PuzzleBoard sidePx={sidePx} fen={position.fen} orientation={orientation} interactive onMove={play} lastMove={position.last}
                                             arrows={mate?.found ? [{...uciSquares(mate.line[0]), color: 'green'}] : []}/>
                            )}
                            left={(
                                null
                            )}
                            right={(
                                <div className="min-w-0 text-boxwood-light flex-1 w-full min-w-0">
                                    <div className="flex flex-wrap gap-2 text-sm">
                                        <button type="button" onClick={() => setMoves((list) => list.slice(0, -1))} disabled={moves.length === 0}
                                                className={buttonClasses('secondary', 'sm')}>
                                            <Undo2 size={14}/> {t('tools.back')}
                                        </button>
                                        <button type="button" onClick={() => setLine(STANDARD_FEN, [])} disabled={standard && moves.length === 0}
                                                className={buttonClasses('secondary', 'sm')}>
                                            <RotateCcw size={14}/> {t('tools.reset')}
                                        </button>
                                        <button type="button" onClick={() => setOrientation(otherColor)}
                                                className={buttonClasses('secondary', 'sm')}>
                                            {t('common.flipBoard')}
                                        </button>
                                        <button type="button" onClick={exportPgn} data-testid="tools-export"
                                                className={buttonClasses('secondary', 'sm')}>
                                            <Download size={14}/> {t('tools.exportPgn')}
                                        </button>
                                        <button type="button" onClick={() => navigate('/', {state: {analyzeFen: position.fen}})} data-testid="tools-analyze"
                                                className={buttonClasses('primary', 'sm')}>
                                            {t('tools.analyzeOnBoard')}
                                        </button>
                                    </div>
                                    {line && <p className="font-mono text-xs text-boxwood/80" data-testid="tools-line">{line}</p>}
                                    <div className="bg-black/30 rounded p-3 flex flex-wrap items-center gap-2 text-sm" data-testid="tools-mate">
                                        <span className="font-bold text-amber-200">{t('tools.findMate')}</span>
                                        <label className="flex items-center gap-1">
                                            {t('tools.mateDepth')}
                                            <select value={mateDepth} onChange={(e) => setMateDepth(Number(e.target.value))} className="field px-1">
                                                {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
                                            </select>
                                        </label>
                                        <button type="button" onClick={() => void searchMate()} disabled={searching} data-testid="tools-mate-search"
                                                className={buttonClasses('primary', 'sm', 'flex gap-1')}>
                                            <Search size={14}/> {t('tools.search')}
                                        </button>
                                        {mate && (
                                            <p className="w-full" data-testid="tools-mate-result">
                                                {mate.found ? t('tools.mateFound', {n: mate.mate_in ?? 0, line: mate.san.join(' ')}) : t('tools.mateNotFound', {n: mateDepth})}
                                            </p>
                                        )}
                                        {mateError && <p role="alert" className="w-full text-rose-300">{renderUiMessage(mateError, t)}</p>}
                                    </div>
                                    {standard
                                        ? <div className="flex flex-col gap-3"><OpeningExplorer moves={moves} onPlay={play}/>{moves.length > 0 && <AddToRepertoire moves={moves}/>}</div>
                                        : <p className="text-sm text-boxwood/70" data-testid="tools-explorer-custom">{t('tools.explorerOnlyStandard')}</p>}
                                </div>
                            )}
                        />
                    )}
                </MainBoardColumn>
            </div>
        );
    }

    return (
        <div className="w-full max-w-6xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="tools-page">
            {heading}
            <div className="flex flex-col gap-2 max-w-2xl">
                <p className="text-sm text-boxwood/80">{t('tools.importHint')}</p>
                <textarea value={importText} onChange={(e) => setImportText(e.target.value)} rows={8} data-testid="tools-import-text"
                          className="field p-2 font-mono text-xs"/>
                {importError && <p role="alert" className="text-sm text-rose-300">{t('tools.importFailed')}</p>}
                <button type="button" onClick={doImport} data-testid="tools-import"
                        className={buttonClasses('primary', 'lg', 'self-start')}>{t('tools.import')}</button>
            </div>
        </div>
    );
}
