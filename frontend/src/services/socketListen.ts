// --- FILE: frontend/src/services/socketListen.ts ---
// Subscribing a component to several game-socket events at once (task 48.13, step 86): a table "event -> listener"
// subscribed in its order, and one function that unsubscribes the same listeners - instead of a list of on() calls and a
// mirrored list of off() calls that had to be kept equal by hand. Used by the main board (hooks/useGameSocket.ts), the
// Chess960 game against a human (chess960/Chess960LiveGame.tsx) and the game chat (chessboard/gameChat.ts).

import {gameSocket} from './gameSocket';
import type {SocketListener} from './gameSocket';

/** Event name -> its listener; each listener declares the fields it reads (SocketListener). */
export type ListenerTable = Record<string, SocketListener<never>>;

/** Subscribes every listener of the table; the returned function unsubscribes exactly those (an effect's cleanup). */
export function listenAll(table: ListenerTable): () => void {
    const entries = Object.entries(table);
    for (const [event, listener] of entries) gameSocket.on(event, listener);
    return () => {
        for (const [event, listener] of entries) gameSocket.off(event, listener);
    };
}
