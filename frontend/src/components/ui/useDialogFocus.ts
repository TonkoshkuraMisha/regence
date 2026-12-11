// --- FILE: frontend/src/components/ui/useDialogFocus.ts ---
// Keyboard focus of a dialog (task 48.8, WAI-ARIA dialog pattern): when the dialog opens, focus moves to its first
// focusable element (or to the dialog itself); Tab and Shift+Tab go round inside it instead of falling out to the page
// underneath; when it closes, focus returns to the element that had it before - usually the button that opened it.
// Only the topmost open dialog keeps Tab (a dialog opened from another one). Every role="dialog" of the client goes
// through this hook (the shared Modal included); tests/test_dialog_focus_guard.py fails on a dialog that does not.
// No data source: it reads only the DOM of the dialog.

import {useEffect, useMemo} from 'react';
import type {RefObject} from 'react';

/** What a keyboard user can reach: enabled controls, links, and anything with a non-negative tabindex. */
const FOCUSABLE = [
    'a[href]', 'area[href]', 'button:not([disabled])', 'input:not([disabled]):not([type="hidden"])',
    'select:not([disabled])', 'textarea:not([disabled])', 'iframe', 'audio[controls]', 'video[controls]',
    '[contenteditable]:not([contenteditable="false"])', '[tabindex]:not([tabindex="-1"])',
].join(',');

/** The open dialogs, the newest last: only the top one keeps Tab inside it. */
const openDialogs: HTMLElement[] = [];

interface DialogFocusOptions {
    /** Keep Tab inside the dialog (a modal one). false - a non-modal panel: focus goes in and comes back, Tab may leave. */
    trap?: boolean;
}

/** Whether an element is shown: neither it nor a parent up to the dialog is display:none or visibility:hidden. */
function shown(el: HTMLElement, root: HTMLElement): boolean {
    for (let node: HTMLElement | null = el; node && node !== root.parentElement; node = node.parentElement) {
        const style = window.getComputedStyle(node);
        if (style.display === 'none' || style.visibility === 'hidden') return false;
    }
    return true;
}

/** The focusable elements of a container, in tab order (hidden and inert ones left out). */
export function focusableIn(container: HTMLElement): HTMLElement[] {
    return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE))
        .filter((el) => !el.closest('[inert]') && el.getAttribute('aria-hidden') !== 'true' && el.tabIndex >= 0
            && shown(el, container));
}

/**
 * Manages the focus of the dialog in ref while active is true: moves focus in, keeps Tab inside (trap) and gives focus
 * back on close or unmount.
 */
export function useDialogFocus(ref: RefObject<HTMLElement | null>, active: boolean, {trap = true}: DialogFocusOptions = {}) {
    // The opener is read while rendering the opening, before React commits it: a child's autoFocus moves focus into the
    // dialog during the commit, so an effect would only see that child (review of #882).
    const opener = useMemo(
        () => (active && typeof document !== 'undefined' && document.activeElement instanceof HTMLElement
            ? document.activeElement : null),
        [active],
    );

    useEffect(() => {
        const dialog = ref.current;
        if (!active || !dialog) return;
        openDialogs.push(dialog);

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
            if (!trap || event.key !== 'Tab' || openDialogs[openDialogs.length - 1] !== dialog) return;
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
            const index = openDialogs.lastIndexOf(dialog);
            if (index >= 0) openDialogs.splice(index, 1);
            // Back to the opener only if it is still on the page and focus is not already somewhere else on purpose.
            const lost = document.activeElement === null || document.activeElement === document.body
                || dialog.contains(document.activeElement);
            if (opener && opener.isConnected && !dialog.contains(opener) && lost) opener.focus();
        };
    }, [ref, active, trap, opener]);
}
