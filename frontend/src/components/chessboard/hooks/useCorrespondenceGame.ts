// --- FILE: frontend/src/components/chessboard/hooks/useCorrespondenceGame.ts ---
// A correspondence game (or a simul board) on the main board (task 48.36): reads GET /correspondence/games/{id}, asks
// again every CORRESPONDENCE_POLL_MS while it is the opponent's move (paused in a hidden tab), and sends the player's
// move (POST .../move with its ply, so a repeat is refused rather than played twice), a draw offer, its answer and a
// resignation. Every answer goes through newerCorrespondenceView (correspondenceGame.ts): one older than the game on
// screen is dropped. A refused action keeps its own text and the game is read again; a failed read shows "could not
// load" until the next answer. Data: services/correspondence.ts (src/api/correspondence.py).

import {useCallback, useEffect, useRef, useState} from 'react';
import {correspondenceApi} from '../../../services/correspondence';
import type {CorrespondenceGame} from '../../../services/correspondence';
import {errorMessage} from '../../../services/apiErrors';
import {everyWhileVisible} from '../../../hooks/useTick';
import {loadFailure} from '../../ui/LoadFailed';
import type {UiMessage} from '../../../i18n';
import {CORRESPONDENCE_POLL_MS, newerCorrespondenceView} from '../correspondenceGame';

export interface CorrespondenceGameState {
    /** The game as the server last told it; null until the first answer. */
    view: CorrespondenceGame | null;
    /** An action is on its way: the board takes no move and the buttons wait. */
    busy: boolean;
    /** The refusal of the last action. */
    error: UiMessage | null;
    /** The last read failed. */
    loadError: UiMessage | null;
    reload: () => void;
    /** Sends the player's move (UCI) at the ply the screen shows. */
    move: (uci: string) => void;
    offerDraw: () => void;
    declineDraw: () => void;
    resign: () => void;
}

export function useCorrespondenceGame(id: number | null): CorrespondenceGameState {
    const [view, setView] = useState<CorrespondenceGame | null>(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<UiMessage | null>(null);
    const [loadError, setLoadError] = useState<UiMessage | null>(null);
    const shown = useRef<CorrespondenceGame | null>(null);

    const show = useCallback((next: CorrespondenceGame) => {
        if (!newerCorrespondenceView(shown.current, next)) return;
        shown.current = next;
        setView(next);
    }, []);

    const reload = useCallback(() => {
        if (id === null) return;
        correspondenceApi.game(id).then((next) => {
            if (next.id !== id) return;
            show(next);
            setLoadError(null);
        }, (err) => setLoadError(loadFailure(err)));
    }, [id, show]);

    useEffect(() => {
        shown.current = null;
        setView(null);
        setError(null);
        setLoadError(null);
        reload();
    }, [reload]);

    const waiting = Boolean(view && view.id === id && view.status === 'active' && !view.my_turn);
    useEffect(() => {
        if (!waiting) return;
        return everyWhileVisible(reload, CORRESPONDENCE_POLL_MS);
    }, [waiting, reload]);

    const act = useCallback((action: (game: CorrespondenceGame) => Promise<CorrespondenceGame>) => {
        const game = shown.current;
        if (!game || busy) return;
        setBusy(true);
        setError(null);
        action(game).then(show, (err) => {
            setError(errorMessage(err, 'common.networkError'));
            reload();
        }).finally(() => setBusy(false));
    }, [busy, show, reload]);

    return {
        view: view && view.id === id ? view : null, busy, error, loadError, reload,
        move: (uci) => act((game) => correspondenceApi.move(game.id, uci, game.moves.length)),
        offerDraw: () => act((game) => correspondenceApi.draw(game.id)),
        declineDraw: () => act((game) => correspondenceApi.declineDraw(game.id)),
        resign: () => act((game) => correspondenceApi.resign(game.id)),
    };
}
