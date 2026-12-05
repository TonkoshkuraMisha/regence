// --- FILE: frontend/src/services/notation.ts ---
// How moves are written in the move lists (task 36.9): letters (Nf3, the English piece letters SAN uses) or figurines
// (♘f3) - figurine algebraic notation is read the same in every language, so a Ukrainian reader is not handed English
// letters. The choice is a per-browser convenience stored in localStorage (regence_notation, never sent to the server);
// Settings changes it, the move lists (chessboard/MoveList.tsx, gameViewer/MoveList.tsx) read it with useNotationStyle.

import {useSyncExternalStore} from 'react';

export const NOTATION_STYLES = ['letters', 'figurines'] as const;
export type NotationStyle = typeof NOTATION_STYLES[number];

const STORAGE_KEY = 'regence_notation';
/** SAN piece letter -> figurine (the outline glyphs, the usual ones in print). */
const FIGURINES: Record<string, string> = {K: '♔', Q: '♕', R: '♖', B: '♗', N: '♘'};

const listeners = new Set<() => void>();

/** The chosen style; letters when nothing is stored or storage is unavailable. */
export function getNotationStyle(): NotationStyle {
    try {
        return localStorage.getItem(STORAGE_KEY) === 'figurines' ? 'figurines' : 'letters';
    } catch {
        return 'letters';  // storage blocked (private mode): the default, nothing to report
    }
}

/** Store the style and redraw every move list. */
export function setNotationStyle(style: NotationStyle): void {
    try {
        localStorage.setItem(STORAGE_KEY, style);
    } catch (err) {
        console.warn('Notation style not stored:', err);  // it still applies until the page reloads
    }
    current = style;
    listeners.forEach((listener) => listener());
}

let current: NotationStyle = getNotationStyle();

function subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
}

/** The style for a component; it re-renders when Settings changes it. */
export function useNotationStyle(): NotationStyle {
    return useSyncExternalStore(subscribe, () => current, () => current);
}

/** A SAN move as the style writes it: the leading piece letter and a promotion piece become figurines. */
export function displaySan(san: string, style: NotationStyle): string {
    if (style === 'letters') return san;
    return san.replace(/^[KQRBN]/, (letter) => FIGURINES[letter]).replace(/=([QRBN])/, (_m, piece: string) => `=${FIGURINES[piece]}`);
}
