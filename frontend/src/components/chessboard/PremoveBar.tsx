// --- FILE: frontend/src/components/chessboard/PremoveBar.tsx ---
// The bar of queued premoves above the move list (task 48.13, step 53, from Chessboard.tsx): each premove as
// "from-to" with its promotion piece, and "Cancel", which drops the whole queue. It lies over the top of the panel below
// it and takes no place of its own (a zero-height holder), so setting and playing a premove does not move the list. The
// texts come from the catalogs (controls.premove, controls.premovePromotion, common.cancel); the queue - usePremoves.

import {Zap} from 'lucide-react';
import {useI18n} from '../../i18n';
import type {Premove} from './hooks/usePremoves';

export interface PremoveBarProps {
    premoves: Premove[];
    onCancel: () => void;
}

export function PremoveBar({premoves, onCancel}: PremoveBarProps) {
    const {t} = useI18n();
    return (
        <div className="relative h-0 -mb-2 z-10 shrink-0" data-testid="premove-holder">
            <div
                data-testid="premove-bar"
                className="absolute inset-x-0 top-0 bg-rose-950/95 px-3 py-1.5 rounded-md border border-rose-500/60 text-xs text-rose-100 flex items-center justify-between shadow">
                <span className="flex items-center gap-1.5 font-bold font-mono">
                    <Zap size={14} className="text-rose-400"/>
                    <span data-testid="premove-queue">
                        {premoves.map((p) => t('controls.premove', {
                            from: p.from,
                            to: p.to,
                            promotion: p.promotion
                                ? t('controls.premovePromotion', {piece: p.promotion.toUpperCase()})
                                : '',
                        })).join(' · ')}
                    </span>
                </span>
                <button
                    type="button"
                    onClick={onCancel}
                    className="px-2 py-0.5 bg-black/40 hover:bg-black/70 rounded text-xs font-sans text-rose-200 transition cursor-pointer"
                >
                    {t('common.cancel')}
                </button>
            </div>
        </div>
    );
}
