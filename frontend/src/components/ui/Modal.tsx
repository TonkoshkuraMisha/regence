// --- FILE: frontend/src/components/ui/Modal.tsx ---
// Modal window (shared design components, owner plan of 18.11; docs/ARCHITECTURE.md#regence-shared-design-components): backdrop, title with
// icon, close cross, closing on Esc and on a click outside the window, keyboard focus kept inside (useDialogFocus). The same look used to be repeated by the sign-in and "Report a
// problem" windows; currently "Report a problem" (beta/ReportProblem.tsx) and "New game"
// (chessboard/NewGameDialog.tsx) are built on the shared Modal, the sign-in window (AuthModal.tsx) still has its own markup. Texts come from the caller (both languages).

import {useEffect, useRef} from 'react';
import type {ReactNode} from 'react';
import {X} from 'lucide-react';
import {useI18n} from '../../i18n';
import {useDialogFocus} from './useDialogFocus';

/** Window width: md - a form, lg - a catalog pick (cards in two or three columns), xl - a catalog with a side panel
 * (the bot catalog of "New game": all masters and the chosen one side by side, no scroll). */
const SIZES = {md: 'max-w-md', lg: 'max-w-3xl', xl: 'max-w-5xl'} as const;

// open - whether the window is shown (a closed one is not rendered and does not listen to Esc); testId gives the window and the cross (testId-close) test labels.
// Without onClose the window must be answered (the message of a mandatory window, task 39.78): no cross, Esc and a click
// outside do nothing.
interface ModalProps {
    open: boolean;
    onClose?: () => void;
    title: ReactNode;
    icon?: ReactNode;
    size?: keyof typeof SIZES;
    testId?: string;
    children: ReactNode;
}

/** Window over the page; the title string becomes the dialog's aria-label. */
export function Modal({open, onClose, title, icon, size = 'md', testId, children}: ModalProps) {
    const {t} = useI18n();
    const dialog = useRef<HTMLDivElement>(null);
    useDialogFocus(dialog, open);   // focus inside, Tab round, back to the opener (task 48.8)
    useEffect(() => {
        if (!open) return;
        const onKey = (event: KeyboardEvent) => {
            if (event.key === 'Escape') onClose?.();
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [open, onClose]);
    if (!open) return null;
    return (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-start sm:items-center justify-center z-50 p-3 sm:p-4 overflow-y-auto"
             onMouseDown={(event) => {
                 if (event.target === event.currentTarget) onClose?.();
             }}>
            <div ref={dialog} role="dialog" aria-modal="true" aria-label={typeof title === 'string' ? title : undefined} data-testid={testId}
                 className={`relative w-full ${SIZES[size]} bg-[#261C14] border-2 border-amber-900/80 rounded-lg p-4 sm:p-5 shadow-heavy text-boxwood-light flex flex-col gap-3 max-h-[calc(100dvh-1.5rem)] overflow-y-auto`}>
                {onClose && (
                    <button type="button" onClick={onClose} title={t('common.closeEsc')} aria-label={t('common.close')}
                            data-testid={testId ? `${testId}-close` : undefined}
                            className="absolute top-3 right-3 p-1 rounded text-boxwood/70 hover:text-amber-200 hover:bg-black/30 transition cursor-pointer">
                        <X size={18}/>
                    </button>
                )}
                <h2 className="text-xl font-bold text-amber-200 flex items-center gap-2 pr-8">{icon}{title}</h2>
                {children}
            </div>
        </div>
    );
}
