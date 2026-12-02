// Where the current focus came from: a pointer (mouse, finger, pen) or the keyboard. Controls that use the arrow keys for
// themselves - the board squares in keyboard play (chessboard/hooks/useBoardKeyboard.ts), tabs (ui/SegmentedControl.tsx) -
// keep the arrows only when the player reached them with the keyboard. After a click on a square or a tab the arrows step
// through the game's moves (chessboard/hooks/useMoveNavigationKeys.ts; owner remark 01.12.2026: after moving pieces with
// the mouse the arrows moved an invisible cursor over the board instead of paging the moves).
// The browser's :focus-visible cannot tell this: Chrome turns it on for a clicked button as soon as any key is pressed.
// So the source is tracked here: a pointer press marks the focus as the pointer's, a Tab press as the keyboard's.

let fromPointer = false;
let installed = false;

/** Starts tracking (once per page; capture phase, so it runs before any control's own handlers). */
function install(): void {
    if (installed || typeof document === 'undefined') return;
    installed = true;
    document.addEventListener('pointerdown', () => {
        fromPointer = true;
    }, true);
    document.addEventListener('keydown', (event) => {
        if (event.key === 'Tab') fromPointer = false;
    }, true);
}

install();

/** Whether the focused control got its focus from a pointer press rather than from Tab. */
export function focusFromPointer(): boolean {
    return fromPointer;
}
