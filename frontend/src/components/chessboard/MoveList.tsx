// --- FILE: frontend/src/components/chessboard/MoveList.tsx ---
// Game move list on the main board: a move can be selected to view the position after it, a button returns to the live
// position. The moves are the chess.js history from Chessboard, laid out in pairs by pairHalfMoves (boardUtils.ts).
// The active move is marked with the active-move-btn class: Chessboard scrolls the list to it (scrollMove.ts). No column
// header ("No. / White / Black"): the numbered pairs speak for themselves, as on other chess sites (29.11). Moves are
// written in letters or figurines as chosen in Settings (services/notation.ts, task 36.9).

import type {RefObject} from 'react';

import type {HalfMovePair} from './boardUtils';
import {useI18n} from '../../i18n';
import {displaySan, useNotationStyle} from '../../services/notation';

export type MovePair = HalfMovePair;

export interface MoveListProps {
    movePairs: MovePair[];
    /** Index of the highlighted ply: the move being shown, and on the live position, the last one. */
    activeMoveIndex: number;
    /** -1 is the live position (the tail of the game); -2 is the start of the game before the first move; otherwise a history ply index. */
    viewIndex: number;
    historyLength: number;
    /** A game against an opponent (PvP/bot) is in progress; otherwise this is free analysis/sandbox. */
    hasActiveSession: boolean;
    /** Scroll container of the list: controlled by the caller (keeps the active move in the middle). */
    scrollRef: RefObject<HTMLDivElement | null>;
    onSelectMove: (idx: number) => void;
    onReturnToLive: () => void;
}

/** Move log in white/black pairs, highlighting the ply currently being viewed. */
export function MoveList({
    movePairs, activeMoveIndex, viewIndex, historyLength, hasActiveSession, scrollRef,
    onSelectMove, onReturnToLive,
}: MoveListProps) {
    const {t} = useI18n();
    const notation = useNotationStyle();
    return (
        // translate="no": moves are notation, and a translated move list stops following the game (see PlayerInfoBar).
        <div
            translate="no"
            className="flex-1 min-h-36 max-h-[50dvh] xl:max-h-none flex flex-col bg-[#1A120B]/90 rounded-md border border-amber-900/50 overflow-hidden shadow-inner">
            <div
                ref={scrollRef}
                className="flex-1 min-h-0 overflow-y-auto divide-y divide-amber-900/15 font-mono text-sm [&::-webkit-scrollbar]:w-1.5 [&::-webkit-scrollbar-thumb]:bg-amber-900/50"
            >
                {movePairs.length === 0 ? (
                    <div
                        className="h-full flex flex-col items-center justify-center p-6 text-center text-boxwood/50 font-sans text-sm gap-1.5">
                        <span className="font-semibold">{t('board.noMoves')}</span>
                        <span className="text-xs text-boxwood/40">
                            {hasActiveSession
                                ? t('board.firstMoveHint')
                                : t('board.sandboxHint')}
                        </span>
                    </div>
                ) : (
                    movePairs.map((pair) => {
                        const isWhiteActive = activeMoveIndex === pair.whiteIdx;
                        const isBlackActive = pair.blackIdx !== undefined && activeMoveIndex === pair.blackIdx;

                        return (
                            <div
                                key={pair.moveNumber}
                                className="grid grid-cols-[44px_1fr_1fr] items-center px-2.5 py-1 hover:bg-white/5 transition-colors"
                            >
                                <span className="text-xs text-amber-500/70 font-bold pl-1 select-none">
                                    {pair.moveNumber}.
                                </span>

                                {pair.whiteSan === undefined ? (
                                    // The game started with Black's move: the first pair has no White move.
                                    <span className="text-boxwood/40 pl-2 select-none">…</span>
                                ) : (
                                    <button
                                        type="button"
                                        onClick={() => onSelectMove(pair.whiteIdx)}
                                        className={`text-left px-2 py-0.5 rounded text-sm font-bold transition truncate cursor-pointer ${
                                            isWhiteActive
                                                ? 'active-move-btn bg-amber-600/40 text-amber-200 border border-amber-500/50 shadow-sm'
                                                : 'text-boxwood-light hover:bg-amber-900/30 hover:text-white'
                                        }`}
                                    >
                                        {displaySan(pair.whiteSan, notation)}
                                    </button>
                                )}

                                {pair.blackSan !== undefined && pair.blackIdx !== undefined ? (
                                    <button
                                        type="button"
                                        onClick={() => onSelectMove(pair.blackIdx!)}
                                        className={`text-left px-2 py-0.5 rounded text-sm font-bold transition truncate cursor-pointer ${
                                            isBlackActive
                                                ? 'active-move-btn bg-amber-600/40 text-amber-200 border border-amber-500/50 shadow-sm'
                                                : 'text-boxwood-light hover:bg-amber-900/30 hover:text-white'
                                        }`}
                                    >
                                        {displaySan(pair.blackSan, notation)}
                                    </button>
                                ) : (
                                    <span/>
                                )}
                            </div>
                        );
                    })
                )}
            </div>

            {viewIndex !== -1 && historyLength > 0 && (
                <button
                    type="button"
                    onClick={onReturnToLive}
                    className="w-full py-1.5 px-3 bg-amber-700/40 hover:bg-amber-700/60 border-t border-amber-500/40 text-amber-200 text-xs font-bold text-center transition shrink-0 cursor-pointer"
                >
                    {t('board.historyView', {
                        position: viewIndex === -2
                            ? t('board.historyStart')
                            : t('board.historyPly', {ply: viewIndex + 1, total: historyLength}),
                    })}
                </button>
            )}
        </div>
    );
}
