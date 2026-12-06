// --- FILE: frontend/src/components/chessboard/PromotionDialog.tsx ---
// Piece choice on pawn promotion: a window over the board, horizontally at the promotion square's file, and
// vertically at the board edge where that square is. A click outside the window or Esc (handled by Chessboard) cancels the move.
// Used by the main board (including for a promotion premove) and by the auxiliary board.
// The window keeps its natural width (w-max) and stays inside the board: it is anchored at the file's position p% and
// shifted left by p% of its own width, so on the a/h edge it touches the board edge instead of overflowing it. Before
// (production, 06.12.2026) it was centred with a clamp; an absolute box near the right edge then shrank to the space left
// of it and the four piece buttons overlapped.

import {X} from 'lucide-react';
import {PROMOTION_OPTIONS} from './boardUtils';
import type {PromotionPiece} from './boardUtils';
import type {PendingPromotion} from './types';
import {useI18n} from '../../i18n';

export interface PromotionDialogProps {
    pendingPromotion: PendingPromotion;
    /** Files/ranks in board display order (taking flipping into account) so as to stand next to the square. */
    displayedFiles: readonly string[];
    displayedRanks: readonly string[];
    renderPieceSvg: (piece: { type: string; color: string }) => React.ReactNode;
    onSelect: (pieceType: PromotionPiece) => void;
    onCancel: () => void;
}

/** Squares across the board: the anchor of a file is the centre of its column, in percent of the board width. */
const FILES_ACROSS = 8;

/**
 * Where the window stands for the file at display index fileIdx (0 - the left column): the percent p used both as the
 * left offset of the window and as its shift to the left in its own width, so it never leaves the board.
 */
export function promotionAnchorPercent(fileIdx: number): number {
    return ((fileIdx + 0.5) / FILES_ACROSS) * 100;
}

/** Pop-up piece choice on pawn promotion: it stands next to the move's destination square. */
export function PromotionDialog({
    pendingPromotion, displayedFiles, displayedRanks, renderPieceSvg, onSelect, onCancel,
}: PromotionDialogProps) {
    const {t} = useI18n();
    const fileIdx = displayedFiles.indexOf(pendingPromotion.to[0]);
    const rankIdx = displayedRanks.indexOf(pendingPromotion.to[1]);
    const openDownwards = rankIdx <= 3;
    const anchor = promotionAnchorPercent(fileIdx);

    return (
        <div
            className="absolute inset-0 z-50 bg-black/55 backdrop-blur-[1px] flex items-center justify-center rounded-[2px]"
            onClick={onCancel}
        >
            <div
                style={{
                    left: `${anchor}%`,
                    top: openDownwards ? '6%' : 'auto',
                    bottom: openDownwards ? 'auto' : '6%',
                    transform: `translateX(-${anchor}%)`
                }}
                data-testid="promotion-dialog"
                onClick={(e) => e.stopPropagation()}
                className="absolute w-max max-w-full bg-[#1A120B] border-2 border-amber-500 rounded-lg p-3 shadow-2xl flex flex-col items-center gap-2.5"
            >
                <div className="flex items-center justify-between w-full gap-3 px-1">
                    <span className="text-xs font-bold uppercase tracking-wider text-amber-300">
                        {t('board.promotionTitle', {square: pendingPromotion.to})}
                    </span>
                    <button
                        type="button"
                        onClick={onCancel}
                        className="text-boxwood/60 hover:text-amber-300 transition cursor-pointer"
                        title={t('common.cancelEsc')}
                        aria-label={t('common.cancelEsc')}
                    >
                        <X size={15}/>
                    </button>
                </div>
                <div className="grid grid-cols-4 gap-2">
                    {PROMOTION_OPTIONS.map((opt) => (
                        <button
                            key={opt.type}
                            type="button"
                            onClick={() => onSelect(opt.type)}
                            className="w-16 max-w-full h-18 rounded-md bg-acacia-dark hover:bg-amber-800/70 border border-amber-600/50 hover:border-amber-300 transition flex flex-col items-center justify-between py-2 px-1 shadow cursor-pointer group"
                            title={opt.label}
                        >
                            <div className="w-10 h-10 flex items-center justify-center overflow-hidden shrink-0">
                                {renderPieceSvg({type: opt.type, color: pendingPromotion.color})}
                            </div>
                            <span className="max-w-full truncate text-xs font-bold text-amber-200 group-hover:text-white leading-none">
                                {opt.label}
                            </span>
                        </button>
                    ))}
                </div>
            </div>
        </div>
    );
}
