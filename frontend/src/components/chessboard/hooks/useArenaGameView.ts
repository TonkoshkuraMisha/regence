// --- FILE: frontend/src/components/chessboard/hooks/useArenaGameView.ts ---
// What the board shows of the arena around the player's own arena game (task 48.13, step 18; from Chessboard.tsx).
// - panelShown: the left column shows the tournament (ArenaGamePanel) instead of the hall while the player's own arena
//   game runs or has just ended (owner request 19.12.2026); never for a spectator.
// - placeOf: the player bars read each player's place from the places the panel reports (onPlaces); a new game or arena
//   starts without the last one's places, since its panel is mounted anew and sends its own.
// - autoReturn: only the end of the arena game this board showed while it ran takes the player back to the arena by
//   itself (task 48.23); a finished game the board opens on later (the server keeps its state a while) does not.
// The pure rules are arenaPanelShown and arenaGameLive; the hook keeps the state.

import {useCallback, useEffect, useState} from 'react';
import type {ArenaPlaces} from '../../arena/ArenaGamePanel';

/** The game on the board, as the arena view needs it. */
export interface ArenaGameInput {
    arenaId: number | null | undefined;
    gameId: number | null;
    finished: boolean;
    spectating: boolean;
}

/** The player's own arena game is on the board, running or just over. */
export function arenaPanelShown({arenaId, gameId, spectating}: ArenaGameInput): boolean {
    return Boolean(arenaId && gameId && !spectating);
}

/** The player's own arena game is on the board and still running. */
export function arenaGameLive(input: ArenaGameInput): boolean {
    return arenaPanelShown(input) && !input.finished;
}

export function useArenaGameView(input: ArenaGameInput) {
    const {arenaId, gameId} = input;
    const panelShown = arenaPanelShown(input);
    const live = arenaGameLive(input);
    const [liveArenaGameId, setLiveArenaGameId] = useState<number | null>(null);
    useEffect(() => {
        if (live) setLiveArenaGameId(gameId);
    }, [live, gameId]);
    const [places, setPlaces] = useState<ArenaPlaces>({});
    useEffect(() => setPlaces({}), [arenaId, gameId]);
    const placeOf = useCallback((name: string) => (panelShown ? places[name] ?? null : null), [panelShown, places]);
    return {panelShown, placeOf, onPlaces: setPlaces, autoReturn: gameId !== null && liveArenaGameId === gameId};
}
