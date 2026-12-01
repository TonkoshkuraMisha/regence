// --- FILE: frontend/src/components/chessboard/hooks/useMoveNavigationKeys.ts ---
// Stepping through a game's moves from the keyboard, the same on every page with move navigation (owner request
// 01.12.2026, as on other chess sites): ← previous move, → next move, ↑ or Home the start, ↓ or End the end. One rule
// set for the play board, the game viewer, the Chess960 archive, the masters' games and the puzzle solution replay -
// before, each page had its own copy, two of them also fired while the player typed in a field, and the masters' games
// had none.
// A key is left alone while the player types (input, textarea, select, contenteditable), when focus is on a control that
// uses the arrows itself (a board square - keyboard play, a radio group, tabs, a slider, a menu, a list box) and was
// reached with the keyboard, and with Ctrl / Alt / Meta / Shift (browser and system shortcuts). A square or a tab that
// only got focus from a click does not keep the arrows (services/a11y/focusSource.ts, owner remark 01.12.2026): after
// moving pieces with the mouse, the arrows page through the moves.

import {useEffect, useRef} from 'react';
import {focusFromPointer} from '../../../services/a11y/focusSource';

export type MoveNavigationAction = 'first' | 'prev' | 'next' | 'last';

const KEY_ACTIONS: Record<string, MoveNavigationAction> = {
    ArrowLeft: 'prev',
    ArrowRight: 'next',
    ArrowUp: 'first',
    Home: 'first',
    ArrowDown: 'last',
    End: 'last',
};

/** Roles of controls that use the arrow keys themselves. */
const ARROW_ROLES = new Set(['radio', 'tab', 'slider', 'option', 'menuitem', 'listbox', 'spinbutton', 'combobox']);

/** Whether the key event belongs to something else than move navigation (see the module description). */
function isForSomethingElse(event: KeyboardEvent): boolean {
    if (event.defaultPrevented || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return true;
    const target = event.target;
    if (!(target instanceof HTMLElement)) return false;
    if (target.isContentEditable || target.closest('input, textarea, select, [contenteditable="true"]')) return true;
    if (focusFromPointer()) return false;
    if (target.dataset.square) return true;
    const role = target.getAttribute('role');
    return role !== null && ARROW_ROLES.has(role);
}

/** The navigation action of a key press, or null when the key is not one or belongs to something else (pure). */
export function moveNavigationAction(event: KeyboardEvent): MoveNavigationAction | null {
    const action = KEY_ACTIONS[event.key];
    if (!action || isForSomethingElse(event)) return null;
    return action;
}

/**
 * Listens to the keyboard on the whole page and calls the handler of the action; a page passes only the actions it
 * has (a replay without first/last passes prev and next). The handlers may change on every render: the latest are
 * used. The key's default (page scrolling) is prevented only when a handler ran.
 */
export function useMoveNavigationKeys(
    handlers: Partial<Record<MoveNavigationAction, () => void>>, enabled: boolean = true,
): void {
    const latest = useRef(handlers);
    latest.current = handlers;
    useEffect(() => {
        if (!enabled) return undefined;
        const onKeyDown = (event: KeyboardEvent) => {
            const action = moveNavigationAction(event);
            const handler = action ? latest.current[action] : undefined;
            if (!handler) return;
            event.preventDefault();
            handler();
        };
        window.addEventListener('keydown', onKeyDown);
        return () => window.removeEventListener('keydown', onKeyDown);
    }, [enabled]);
}
