// --- FILE: frontend/src/components/chessboard/hooks/useCorrespondenceGame.ts ---
// A correspondence game (or a simul board) on the main board (task 48.36): reads GET /correspondence/games/{id}, asks
// again every CORRESPONDENCE_POLL_MS while it is the opponent's move (paused in a hidden tab), and sends the player's
// move (POST .../move with its ply, so a repeat is refused rather than played twice), a draw offer, its answer and a
// resignation. Every answer goes through newerCorrespondenceView (correspondenceGame.ts): one older than the game on
// screen is dropped, and so is a read sent before an action and answered after it. An answer that says nothing new keeps
// the view as it was, so a poll does not pull the player back from the move being studied; `revision` grows whenever
// the board must show the server's position again - a changed game or a refused action (the move shown at once is taken
// back). A refused action keeps its own text and the game is read again; a failed read shows "could not load" until the
// next answer. A second action in the same moment as the first is not sent (busyRef). Data: services/correspondence.ts (src/api/correspondence.py).

import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {correspondenceApi} from '../../../services/correspondence';
import type {CorrespondenceGame} from '../../../services/correspondence';
import {errorMessage, loadFailure} from '../../../services/apiErrors';
import {everyWhileVisible} from '../../../hooks/useTick';
import type {UiMessage} from '../../../i18n';
import {CORRESPONDENCE_POLL_MS, newerCorrespondenceView} from '../correspondenceGame';

export interface CorrespondenceGameState {
    /** The game as the server last told it; null until the first answer. */
    view: CorrespondenceGame | null;
    /** Grows whenever the board must put the server's position again: a changed game or a refused action. */
    revision: number;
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

/** The same game in the same state: nothing for the screen to change. */
const sameGame = (a: CorrespondenceGame | null, b: CorrespondenceGame) => a !== null && JSON.stringify(a) === JSON.stringify(b);

export function useCorrespondenceGame(id: number | null): CorrespondenceGameState {
    const [view, setView] = useState<CorrespondenceGame | null>(null);
    const [revision, setRevision] = useState(0);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<UiMessage | null>(null);
    const [loadError, setLoadError] = useState<UiMessage | null>(null);
    const shown = useRef<CorrespondenceGame | null>(null);
    const busyRef = useRef(false);
    // The number of the latest read or action: a read answered after a later request was sent is dropped.
    const asked = useRef(0);

    const show = useCallback((next: CorrespondenceGame) => {
        if (!newerCorrespondenceView(shown.current, next) || sameGame(shown.current, next)) return;
        shown.current = next;
        setView(next);
        setRevision((n) => n + 1);
    }, []);

    const reload = useCallback(() => {
        if (id === null) return;
        const ticket = ++asked.current;
        correspondenceApi.game(id).then((next) => {
            if (next.id !== id || ticket !== asked.current) return;
            show(next);
            setLoadError(null);
        }, (err) => {
            if (ticket === asked.current) setLoadError(loadFailure(err));
        });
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
        if (!game || busyRef.current) return;
        busyRef.current = true;
        ++asked.current;   // a read already on its way answers the game from before this action
        setBusy(true);
        setError(null);
        action(game).then(show, (err) => {
            setError(errorMessage(err, 'common.networkError'));
            setRevision((n) => n + 1);   // the board takes back the move it showed at once
            reload();
        }).finally(() => {
            busyRef.current = false;
            setBusy(false);
        });
    }, [show, reload]);

    const move = useCallback((uci: string) => act((game) => correspondenceApi.move(game.id, uci, game.moves.length)), [act]);
    const offerDraw = useCallback(() => act((game) => correspondenceApi.draw(game.id)), [act]);
    const declineDraw = useCallback(() => act((game) => correspondenceApi.declineDraw(game.id)), [act]);
    const resign = useCallback(() => act((game) => correspondenceApi.resign(game.id)), [act]);
    const current = view && view.id === id ? view : null;
    return useMemo(() => ({
        view: current, revision, busy, error, loadError, reload, move, offerDraw, declineDraw, resign,
    }), [current, revision, busy, error, loadError, reload, move, offerDraw, declineDraw, resign]);
}
