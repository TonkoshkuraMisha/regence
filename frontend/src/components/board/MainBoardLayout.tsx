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
// and every game it hosts adds its own part under it.

import {createContext, useContext} from 'react';
import type {ReactNode} from 'react';
import {useI18n} from '../../i18n';
import {useMainBoardSide} from '../chessboard/hooks/useMainBoardSide';
import {useMediaQuery} from '../chessboard/hooks/useMediaQuery';
import {WIDE_LAYOUT_QUERY} from '../chessboard/boardUtils';
import {BoardResizeCorner} from '../chessboard/BoardResizeCorner';
import {PlayerInfoBar} from '../chessboard/PlayerInfoBar';
import {useClaimSingleScreen} from '../nav/singleScreen';

/** The top of the left column a hosting page gives every game it hosts (see the file header); none by default. */
const ColumnContext = createContext<ReactNode>(null);

/** A hosting page's part of the left column for the shells inside it. */
export function MainBoardColumn({content, children}: {content: ReactNode; children: ReactNode}) {
    return <ColumnContext.Provider value={content}>{children}</ColumnContext.Provider>;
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
    /** A replayed game's players by colour: the bars name them instead of "Opponent" and "You". */
    players?: {white: string; black: string};
    testId?: string;
}

/** The left and the right panel share the game hall's look. */
const PANEL_CLASS = 'w-full xl:h-full bg-acacia/85 p-3 rounded-xl shadow-heavy flex flex-col gap-2 text-boxwood-light shrink-0';

/** The main board shell (see the file header). */
export function MainBoardLayout({orientation, left, right, board, players, testId}: MainBoardLayoutProps) {
    const {t} = useI18n();
    const hosted = useContext(ColumnContext);
    useClaimSingleScreen();
    const barsBeside = useMediaQuery(WIDE_LAYOUT_QUERY);
    const {sidePx, measureRef, isResizing, onResizePointerDown, onResizeDoubleClick} = useMainBoardSide();
    const whiteBelow = orientation === 'white';
    const bar = (white: boolean, label: string) => (
        <PlayerInfoBar boardWidthPx={barsBeside ? undefined : sidePx} isResizing={isResizing} botProfile={null}
                       isWhiteSide={white} idleLabel={label} showGameInfo={false} playerInfo={NOBODY}
                       hasRatingInfo={false} capturedSymbols={[]} advantage={0} timeMs={0} clock={false}/>
    );
    const topBar = bar(!whiteBelow, players
        ? (whiteBelow ? players.black : players.white) : t(whiteBelow ? 'board.opponentBlack' : 'board.opponentWhite'));
    const bottomBar = bar(whiteBelow, players
        ? (whiteBelow ? players.white : players.black) : t(whiteBelow ? 'board.youWhite' : 'board.youBlack'));

    return (
        <div data-testid={testId ?? 'main-board-layout'}
             className="w-full max-w-[1920px] h-full flex flex-col xl:flex-row items-center xl:items-stretch justify-between gap-3 px-1 xl:overflow-hidden relative">
            <div data-testid="main-board-left"
                 className={`${PANEL_CLASS} xl:w-[400px] 2xl:w-[440px] order-2 xl:order-1 xl:overflow-y-auto`}>
                {hosted}
                {left}
            </div>

            <div className="xl:h-full flex flex-col items-center justify-center gap-1 order-1 xl:order-2 shrink-0"
                 data-testid="board-column">
                {!barsBeside && topBar}
                <div ref={measureRef} style={{width: `${sidePx}px`, height: `${sidePx}px`}}
                     className={`relative shrink-0 group/board rounded-xl ${isResizing ? 'ring-2 ring-amber-500/60' : ''}`}>
                    {board(sidePx)}
                    <BoardResizeCorner sidePx={sidePx} isResizing={isResizing} onPointerDown={onResizePointerDown}
                                       onDoubleClick={onResizeDoubleClick}/>
                </div>
                {!barsBeside && bottomBar}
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
