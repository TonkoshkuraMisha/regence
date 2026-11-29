// --- FILE: frontend/src/components/chessboard/SandboxTools.tsx ---
// Free-board position tools in the "..." panel under the move list (29.11: they were always on screen under the moves, and
// most players never need them): a position from FEN and resetting the board. "Undo move" stays among the visible buttons
// (GameControlsPanel). The component sends nothing: Chessboard checks and sets the position (validateFen in boardUtils.ts).

import {useState} from 'react';
import {Grid3x3, RotateCcw} from 'lucide-react';
import {useI18n} from '../../i18n';

export interface SandboxToolsProps {
    historyLength: number;
    /** The board holds a position loaded from FEN: reset is available even without moves. */
    hasCustomPosition: boolean;
    /** Sets a position from FEN; returns an error text or null. */
    onLoadFen: (fen: string) => string | null;
    onReset: () => void;
}

/** A FEN field with "Set up" and the "Reset board" button. */
export function SandboxTools({historyLength, hasCustomPosition, onLoadFen, onReset}: SandboxToolsProps) {
    const {t} = useI18n();
    const [fenInput, setFenInput] = useState('');
    const [fenError, setFenError] = useState<string | null>(null);

    const submitFen = (e: React.FormEvent) => {
        e.preventDefault();
        if (!fenInput.trim()) return;
        const error = onLoadFen(fenInput);
        setFenError(error);
        if (!error) setFenInput('');
    };

    return (
        <div className="flex flex-col gap-1.5" data-testid="sandbox-tools">
            <form onSubmit={submitFen} className="flex flex-col gap-1">
                <div className="flex gap-1.5">
                    <input
                        type="text"
                        value={fenInput}
                        onChange={(e) => {
                            setFenInput(e.target.value);
                            setFenError(null);
                        }}
                        maxLength={100}
                        spellCheck={false}
                        aria-label={t('controls.fenLabel')}
                        placeholder={t('controls.fenPlaceholder')}
                        className="flex-1 min-w-0 px-2 py-1.5 rounded bg-black/40 border border-amber-900/60 text-boxwood-light text-xs font-mono outline-none focus:border-amber-500"
                    />
                    <button
                        type="submit"
                        disabled={!fenInput.trim()}
                        title={t('controls.setPositionHint')}
                        className="px-2.5 py-1.5 rounded border border-amber-700/50 bg-black/45 text-amber-200 text-xs font-bold hover:bg-black/65 transition cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed flex items-center gap-1.5 shrink-0"
                    >
                        <Grid3x3 size={13}/> {t('controls.setPosition')}
                    </button>
                </div>
                {fenError && <div role="alert" className="text-xs text-red-300">{fenError}</div>}
            </form>
            <button
                type="button"
                disabled={historyLength === 0 && !hasCustomPosition}
                onClick={onReset}
                className="self-start flex items-center gap-1.5 px-2.5 py-1.5 rounded text-amber-300 text-xs font-bold hover:bg-black/40 transition disabled:opacity-40 cursor-pointer"
            >
                <RotateCcw size={14}/> {t('controls.resetBoard')}
            </button>
        </div>
    );
}
