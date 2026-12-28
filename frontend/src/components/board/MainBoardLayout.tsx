// --- FILE: frontend/src/components/board/MainBoardLayout.tsx ---
// The main board shell (task 48.40, owner request 27.12.2026: "every puzzle, every test, every game - everything that
// has to do with the board looks and happens on the main board, as during a game"). The same three columns as the game
// hall (Chessboard.tsx): on the left a panel with the page's own content (the task, the section, the progress), in the
// centre the board at the main board's side (useMainBoardSide: the player's chosen size, stretched by the corner, fitted
// to the window), on the right a panel with the player bars at its top and bottom - the opponent's side and "You" - and
// the page's controls between them (a replayed game - a classic, a master's game - names its players instead). Below the wide layout (WIDE_LAYOUT_QUERY) the board goes first, the bars stand above
// and below it at its width, and the panels follow, as in a game. While mounted the shell holds the window's height for
// the board (nav/singleScreen.ts). The page draws the board itself through `board(sidePx)` - PuzzleBoard with sidePx,
// which takes the main board's look - and keeps every rule of right and wrong. A page that hosts games of its own (the
// trainers' page) gives the top of the left column once through MainBoardColumn - the way back, the title, the rules -
// and every game it hosts adds its own part under it. Until a hosted game mounts its shell (it loads its positions, or
// found none) MainBoardColumn shows that part itself above the game's line, so the page never loses its title and way back.
// A finished game under review (the game viewer) names its players with their ratings on the bars (gamePlayers) and puts
// the evaluation bar beside the board (beside, besidePx: its room is kept out of the board's width).

import {createContext, useCallback, useContext, useLayoutEffect, useMemo, useState} from 'react';
import type {ReactNode} from 'react';
import {useI18n} from '../../i18n';
import {useMainBoardSide} from '../chessboard/hooks/useMainBoardSide';
import {useMediaQuery} from '../chessboard/hooks/useMediaQuery';
import {WIDE_LAYOUT_QUERY} from '../chessboard/boardUtils';
import {BoardResizeCorner} from '../chessboard/BoardResizeCorner';
import {PlayerInfoBar} from '../chessboard/PlayerInfoBar';
import {useClaimSingleScreen} from '../nav/singleScreen';
import type {GamePlayer} from '../chessboard/types';

/** A hosting page's part of the left column and the claim a mounted shell makes on it (see the file header). */
interface HostedColumn {
    content: ReactNode;
    /** A shell shows the content from now on; the returned function gives it back. */
    claim: () => () => void;
}

const ColumnContext = createContext<HostedColumn | null>(null);

/**
 * A hosting page's part of the left column for the shells inside it. While no shell is mounted the part stands above
 * the children itself; a shell's claim is made in a layout effect, so the part never shows twice on screen.
 */
export function MainBoardColumn({content, children}: {content: ReactNode; children: ReactNode}) {
    const [shells, setShells] = useState(0);
    const claim = useCallback(() => {
        setShells((n) => n + 1);
        return () => setShells((n) => n - 1);
    }, []);
    const value = useMemo(() => ({content, claim}), [content, claim]);
    return (
        <ColumnContext.Provider value={value}>
            {shells === 0 && (
                <div className="w-full max-w-5xl mx-auto flex flex-col gap-3 text-boxwood-light" data-testid="main-board-column-unhosted">
                    {content}
                </div>
            )}
            {children}
        </ColumnContext.Provider>
    );
}

/** No player behind a bar: the bar shows its label only. */
const NOBODY = {username: '', rating: ''};

export interface MainBoardLayoutProps {
    /** The player's side: the bottom bar is "You", the top one the opponent's colour. */
    orientation: 'white' | 'black';
    /** The left panel: the page's content (the task, the section, the progress, the way back). */
    left: ReactNode;
    /** The right panel between the player bars: the verdict, the controls. */
    right: ReactNode;
    /** The board at the main board's side (CSS px, whole device pixels per square). */
    board: (sidePx: number) => ReactNode;
    /**
     * A replayed game's players by colour: the bars name them instead of "Opponent" and "You"; 'sides' - a board nobody
     * plays as the player (a study room, the tools, a game played by turns on one screen): the bars read White and Black.
     */
    players?: {white: string; black: string} | 'sides';
    /** A game's players with their ratings, as a game's bars show them (no clock): the game viewer. Wins over players. */
    gamePlayers?: {white: GamePlayer; black: GamePlayer};
    /** Drawn left of the board at its height: the evaluation bar of a review. */
    beside?: (sidePx: number) => ReactNode;
    /** The width `beside` takes with its gap, CSS px: kept out of the board's side so the row fits the window. */
    besidePx?: number;
    testId?: string;
}

/** The left and the right panel share the game hall's look. */
const PANEL_CLASS = 'w-full xl:h-full bg-acacia/85 p-3 rounded-xl shadow-heavy flex flex-col gap-2 text-boxwood-light shrink-0';

/** The main board shell (see the file header). */
export function MainBoardLayout({orientation, left, right, board, players, gamePlayers, beside, besidePx = 0, testId}: MainBoardLayoutProps) {
    const {t} = useI18n();
    const hosted = useContext(ColumnContext);
    const claimColumn = hosted?.claim;
    useLayoutEffect(() => claimColumn?.(), [claimColumn]);
    useClaimSingleScreen();
    const barsBeside = useMediaQuery(WIDE_LAYOUT_QUERY);
    const {sidePx, measureRef, isResizing, onResizePointerDown, onResizeDoubleClick} = useMainBoardSide(besidePx);
    const whiteBelow = orientation === 'white';
    const bar = (white: boolean, label: string) => (
        <PlayerInfoBar boardWidthPx={barsBeside ? undefined : sidePx} isResizing={isResizing} botProfile={null}
                       isWhiteSide={white} idleLabel={label} showGameInfo={Boolean(gamePlayers)}
                       playerInfo={gamePlayers ? gamePlayers[white ? 'white' : 'black'] : NOBODY}
                       hasRatingInfo={false} capturedSymbols={[]} advantage={0} timeMs={0} clock={false}/>
    );
    const names = players === 'sides' ? {white: t('common.white'), black: t('common.black')} : players;
    const topBar = bar(!whiteBelow, names
        ? (whiteBelow ? names.black : names.white) : t(whiteBelow ? 'board.opponentBlack' : 'board.opponentWhite'));
    const bottomBar = bar(whiteBelow, names
        ? (whiteBelow ? names.white : names.black) : t(whiteBelow ? 'board.youWhite' : 'board.youBlack'));

    const boardStack = (
        <>
            {!barsBeside && topBar}
            <div ref={measureRef} style={{width: `${sidePx}px`, height: `${sidePx}px`}}
                 className={`relative shrink-0 group/board rounded-xl ${isResizing ? 'ring-2 ring-amber-500/60' : ''}`}>
                {board(sidePx)}
                <BoardResizeCorner sidePx={sidePx} isResizing={isResizing} onPointerDown={onResizePointerDown}
                                   onDoubleClick={onResizeDoubleClick}/>
            </div>
            {!barsBeside && bottomBar}
        </>
    );

    return (
        <div data-testid={testId ?? 'main-board-layout'}
             className="w-full max-w-[1920px] h-full flex flex-col xl:flex-row items-center xl:items-stretch justify-between gap-3 px-1 xl:overflow-hidden relative">
            <div data-testid="main-board-left"
                 className={`${PANEL_CLASS} xl:w-[400px] 2xl:w-[440px] order-2 xl:order-1 xl:overflow-y-auto`}>
                {hosted?.content}
                {left}
            </div>

            <div className="xl:h-full flex flex-col items-center justify-center gap-1 order-1 xl:order-2 shrink-0"
                 data-testid="board-column">
                {beside ? (
                    // The bars stay in the board's own column, so they line up with the board and the height fit walks
                    // up from the board through them (useBoardHeightFit); the thing beside stands left of that column
                    // and brings its own gap (counted in besidePx).
                    <div className="flex items-center shrink-0">
                        {beside(sidePx)}
                        <div className="flex flex-col items-center gap-1">{boardStack}</div>
                    </div>
                ) : boardStack}
            </div>

            <div data-testid="main-board-right"
                 className={`${PANEL_CLASS} xl:w-[390px] 2xl:w-[430px] order-3 xl:overflow-hidden`}>
                {barsBeside && topBar}
                <div className="flex-1 min-h-0 flex flex-col gap-2 xl:overflow-y-auto">{right}</div>
                {barsBeside && bottomBar}
            </div>
        </div>
    );
}
