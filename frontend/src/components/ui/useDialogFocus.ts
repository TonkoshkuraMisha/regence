// --- FILE: frontend/src/components/ui/useDialogFocus.ts ---
// Keyboard focus of a dialog (task 48.8, WAI-ARIA dialog pattern): when the dialog opens, focus moves to its first
// focusable element (or to the dialog itself); Tab and Shift+Tab go round inside it instead of falling out to the page
// underneath; when it closes, focus returns to the element that had it before - usually the button that opened it.
// Every role="dialog" of the client goes through this hook (the shared Modal included); tests/test_dialog_focus_guard.py
// fails on a dialog that does not. No data source: it reads only the DOM of the dialog.

import {useEffect} from 'react';
import type {RefObject} from 'react';

/** What a keyboard user can reach: enabled controls, links, and anything with a non-negative tabindex. */
const FOCUSABLE = [
    'a[href]', 'area[href]', 'button:not([disabled])', 'input:not([disabled]):not([type="hidden"])',
    'select:not([disabled])', 'textarea:not([disabled])', 'iframe', 'audio[controls]', 'video[controls]',
    '[contenteditable]:not([contenteditable="false"])', '[tabindex]:not([tabindex="-1"])',
].join(',');

interface DialogFocusOptions {
    /** Keep Tab inside the dialog (a modal one). false - a non-modal panel: focus goes in and comes back, Tab may leave. */
    trap?: boolean;
}

/** The focusable elements of a container, in tab order (hidden ones left out). */
export function focusableIn(container: HTMLElement): HTMLElement[] {
    return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE))
        .filter((el) => !el.hasAttribute('inert') && el.getAttribute('aria-hidden') !== 'true' && el.tabIndex >= 0);
}

/**
 * Manages the focus of the dialog in ref while active is true: moves focus in, keeps Tab inside (trap) and gives focus
 * back on close or unmount.
 */
export function useDialogFocus(ref: RefObject<HTMLElement | null>, active: boolean, {trap = true}: DialogFocusOptions = {}) {
    useEffect(() => {
        const dialog = ref.current;
        if (!active || !dialog) return;
        const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;

        // Focus the first control, unless something inside already has focus (an autoFocus field).
        if (!dialog.contains(document.activeElement)) {
            const first = focusableIn(dialog)[0];
            if (first) {
                first.focus();
            } else {
                if (!dialog.hasAttribute('tabindex')) dialog.setAttribute('tabindex', '-1');
                dialog.focus();
            }
        }

        const onKeyDown = (event: KeyboardEvent) => {
            if (!trap || event.key !== 'Tab') return;
            const items = focusableIn(dialog);
            if (items.length === 0) {
                event.preventDefault();
                dialog.focus();
                return;
            }
            const first = items[0];
            const last = items[items.length - 1];
            const current = document.activeElement;
            const outside = !dialog.contains(current);
            if (event.shiftKey && (current === first || current === dialog || outside)) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && (current === last || outside)) {
                event.preventDefault();
                first.focus();
            }
        };
        document.addEventListener('keydown', onKeyDown);

        return () => {
            document.removeEventListener('keydown', onKeyDown);
            // Back to the opener only if it is still on the page and focus is not already somewhere else on purpose.
            const lost = document.activeElement === null || document.activeElement === document.body
                || dialog.contains(document.activeElement);
            if (opener && opener.isConnected && lost) opener.focus();
        };
    }, [ref, active, trap]);
}
