// --- FILE: frontend/src/components/chessboard/hooks/usePremoves.ts ---
// Premoves: a queue of moves set during the opponent's turn (no more than MAX_PREMOVES). The board shows the position "as
// if the premoves were played"; the first premove is executed as soon as the opponent has moved, and if it became illegal,
// the queue is cleared. The queue lives only in the browser: the server knows nothing about premoves until the next one is
// sent as an ordinary move (make_move with the is_premove flag). Works in games against a human and a bot.
//
// Several tabs of one live game (task 41.8): moves may come from any tab - the server applies the first one for a
// half-move and refuses the rest (ply_mismatch). Premoves are ONE queue per game across the player's tabs, kept in sync
// over a BroadcastChannel named after the game (syncKey): setting, extending or clearing it in one tab shows in all, and
// only the tab that changed it last executes it - so two tabs never fire two premoves for one turn, and a premove set
// long ago in a forgotten tab does not fire after the player moved elsewhere (a change anywhere takes over the queue).
// A tab that closes while it owns the queue clears it everywhere. Without BroadcastChannel each tab keeps its own.

import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {isChess960, rulesLike} from '../rules';
import type {BoardRules} from '../rules';
import {colorLetter, isPromotionMove, turnColor} from '../boardUtils';
import type {PromotionPiece} from '../boardUtils';
import type {SoundEventType} from '../../../services/soundEngine';

export interface Premove {
    from: string;
    to: string;
    promotion?: PromotionPiece;
}

export interface UsePremovesOptions {
    game: BoardRules;
    myColor: 'white' | 'black';
    gameOverResult: string | null;
    /** -1 is the live position; any other value is history viewing, premoves are not executed. */
    viewIndex: number;
    /** Premoves make sense only in PvP and bot games, not in free analysis. */
    isOpponentControlled: boolean;
    /** Ordinary board move (Chessboard.executeMove); returns false if the move is impossible. */
    executeMove: (from: string, to: string, explicitPromotion?: PromotionPiece, isPremoveMove?: boolean) => boolean;
    playAudio: (type: SoundEventType) => void;
    /** Clears the square selection and aborts the current drag so that a premove starts "clean". */
    clearSelection: () => void;
    /** Opens the piece choice dialog for a promotion premove (with isPremove: true, the choice comes back here). */
    openPromotionDialog: (p: { from: string; to: string; color: 'w' | 'b'; isPremove: true }) => void;
    /** The live game the queue belongs to (its id): the queue is shared with the player's other tabs of it (41.8). */
    syncKey?: string | null;
}

/** The message one tab sends its sibling tabs: the whole new queue. */
interface QueueMessage {
    queue: Premove[];
}

/** The channel of one game's premove queue (task 41.8); null where BroadcastChannel does not exist. */
export function premoveChannel(syncKey: string): BroadcastChannel | null {
    return typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(`regence-premoves-${syncKey}`);
}

/** How many premoves can be set in a row. */
export const MAX_PREMOVES = 8;

/**
 * Position "as if the premoves were already played": pieces are simply rearranged (without rules checking, which happens on execution),
 * castling moves the rook too, a promotion places the chosen piece. It is used to pick pieces for the next premoves
 * and to draw the board while the queue is non-empty. A Fischer castling premove is the king onto its own rook: the
 * king goes to the g- or c-file and the rook beside it, to the f- or d-file (the rook on the king's side of it).
 */
export function applyPremoves(game: BoardRules, premoves: Premove[]): BoardRules {
    const view = rulesLike(game, game.fen());
    const chess960 = isChess960(game);
    for (const move of premoves) {
        const piece = view.get(move.from as never);
        if (!piece) continue;
        const target = view.get(move.to as never);
        if (chess960 && piece.type === 'k' && target?.type === 'r' && target.color === piece.color) {
            const rank = move.from[1];
            const kingSide = move.to > move.from;
            view.remove(move.from as never);
            view.remove(move.to as never);
            view.put(piece, `${kingSide ? 'g' : 'c'}${rank}` as never);
            view.put(target, `${kingSide ? 'f' : 'd'}${rank}` as never);
            continue;
        }
        view.remove(move.from as never);
        view.put(move.promotion ? {type: move.promotion, color: piece.color} : piece, move.to as never);
        const fileShift = move.to.charCodeAt(0) - move.from.charCodeAt(0);
        if (!chess960 && piece.type === 'k' && Math.abs(fileShift) === 2) {
            const rank = move.from[1];
            const [rookFrom, rookTo] = fileShift > 0 ? [`h${rank}`, `f${rank}`] : [`a${rank}`, `d${rank}`];
            const rook = view.get(rookFrom as never);
            if (rook && rook.type === 'r' && rook.color === piece.color) {
                view.remove(rookFrom as never);
                view.put(rook, rookTo as never);
            }
        }
    }
    return view;
}

export interface UsePremovesResult {
    /** First premove of the queue (it will be executed next). */
    premove: Premove | null;
    /** The whole premove queue. */
    premoves: Premove[];
    /** Position after the queue's premoves (see applyPremoves). */
    premoveView: BoardRules;
    /** null clears the whole queue; a premove replaces the queue with itself alone. */
    setPremove: (value: Premove | null) => void;
    /** Puts a move into a premove (or opens the promotion dialog); called on the opponent's turn. */
    scheduleOrPromotePremove: (from: string, to: string, explicitPromotion?: PromotionPiece) => void;
}

/**
 * Premove: while the opponent is to move, the player can specify their next moves in advance (up to MAX_PREMOVES). As soon as
 * the position confirms that it is the player's turn, the first premove is executed automatically through
 * executeMove with isPremoveMove=true: the client reports zero think time and the is_premove flag. The clock is
 * still run by the server by its own time; the flag is needed by anti-cheat (such a move is not counted in the move rhythm, and
 * the server trusts the flag only if it itself sees an almost instant move).
 */
export function usePremoves({
    game, myColor, gameOverResult, viewIndex, isOpponentControlled, executeMove, playAudio,
    clearSelection, openPromotionDialog, syncKey = null,
}: UsePremovesOptions): UsePremovesResult {
    const [premoves, setQueue] = useState<Premove[]>([]);
    const premoveView = useMemo(() => (premoves.length ? applyPremoves(game, premoves) : game), [game, premoves]);
    const channelRef = useRef<BroadcastChannel | null>(null);
    // Whether this tab executes the queue: it changed it last (or no sibling tab ever did).
    const ownerRef = useRef(true);
    const queueRef = useRef<Premove[]>([]);

    // A local change: this tab owns the queue now and tells its sibling tabs.
    const setPremoves = useCallback((update: Premove[] | ((queue: Premove[]) => Premove[])) => {
        const next = typeof update === 'function' ? update(queueRef.current) : update;
        queueRef.current = next;
        ownerRef.current = true;
        setQueue(next);
        channelRef.current?.postMessage({queue: next} satisfies QueueMessage);
    }, []);
    const setPremove = useCallback((value: Premove | null) => setPremoves(value ? [value] : []), [setPremoves]);

    useEffect(() => {
        if (!syncKey) return undefined;
        const channel = premoveChannel(syncKey);
        if (!channel) return undefined;
        channelRef.current = channel;
        channel.onmessage = (event: MessageEvent<QueueMessage>) => {
            const queue = Array.isArray(event.data?.queue) ? event.data.queue : [];
            // A sibling tab changed the queue: it executes it; this tab only shows it.
            queueRef.current = queue;
            ownerRef.current = false;
            setQueue(queue);
        };
        // Closing the tab that owns a queue: nobody would execute it - clear it in the other tabs.
        const release = () => {
            if (ownerRef.current && queueRef.current.length) channel.postMessage({queue: []} satisfies QueueMessage);
        };
        window.addEventListener('pagehide', release);
        return () => {
            window.removeEventListener('pagehide', release);
            release();
            channel.close();
            channelRef.current = null;
        };
    }, [syncKey]);

    const scheduleOrPromotePremove = useCallback((from: string, to: string, explicitPromotion?: PromotionPiece) => {
        if (from === to) return;
        // The piece comes from the square where it will be after the already placed premoves (a chain: Nf3, then Ng5).
        const piece = premoveView.get(from as never);
        const myColorChar = colorLetter(myColor);
        if (!piece || piece.color !== myColorChar) {
            clearSelection();
            return;
        }

        const isPawnPromotion = isPromotionMove(piece, to);

        if (isPawnPromotion && !explicitPromotion) {
            openPromotionDialog({from, to, color: myColorChar, isPremove: true});
            clearSelection();
            return;
        }

        const next = {from, to, promotion: isPawnPromotion ? (explicitPromotion || 'q') : undefined};
        // Beyond MAX_PREMOVES a premove does not enter the queue (the sound still plays).
        setPremoves((queue) => (queue.length >= MAX_PREMOVES ? queue : [...queue, next]));
        playAudio('premove');
        clearSelection();
    }, [premoveView, myColor, playAudio, clearSelection, openPromotionDialog, setPremoves]);

    // Execution: fires on every new position; waits until the turn passes to the player and the board shows the live position.
    useEffect(() => {
        if (premoves.length === 0 || gameOverResult || viewIndex !== -1 || !isOpponentControlled) return;
        if (!ownerRef.current) return;  // a sibling tab owns the queue and executes it (41.8)

        const currentTurnColor = turnColor(game);
        if (currentTurnColor !== myColor) return;

        // The first premove is executed; if it became impossible (the opponent replied differently), the whole queue is cleared:
        // the rest were built on it.
        const [first, ...rest] = premoves;
        const played = executeMove(first.from, first.to, first.promotion || 'q', true);
        setPremoves(played ? rest : []);
    }, [game, premoves, isOpponentControlled, myColor, gameOverResult, viewIndex, executeMove, setPremoves]);

    return {premove: premoves[0] ?? null, premoves, premoveView, setPremove, scheduleOrPromotePremove};
}
