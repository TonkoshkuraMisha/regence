// A tournament game against a bot on the board (task 15.3; task 48.13, step 20). The tournament page sends the game as
// a route intent; the board takes it only when free (no PvP game, no bot game in progress), sets the tournament's time
// control and starts the game once that control is applied - so the clocks of the player and the bot run at the
// tournament's minutes and increment and the server accepts the saved game. The tournament and its game stay linked to
// the board for the banner and the abort (setLink also restores them with a resumed bot game). The pure rule is
// tournamentControlApplied; the hook keeps the pending game and the link. Source: services/tournaments.ts.

import {useCallback, useEffect, useState} from 'react';
import {controlMs} from '../../../config/timeControls';
import type {TournamentGameStart} from '../../../services/tournaments';
import {NOT_NOW, useRouteIntent} from './useRouteIntent';

/** Whether the board's time control is the tournament game's (minutes and seconds compared as whole milliseconds). */
export function tournamentControlApplied(game: TournamentGameStart, baseMinutes: number, incSeconds: number): boolean {
    const {baseMs, incrementMs} = controlMs(baseMinutes, incSeconds);
    return baseMs === game.baseTimeMs && incrementMs === game.incrementMs;
}

export interface TournamentGameStartOptions {
    /** The tournament game the previous page sent, if any. */
    intent: TournamentGameStart | null | undefined;
    /** No PvP game and no bot game in progress: only then is the intent taken. */
    boardFree: boolean;
    /** Sets the board's time control (minutes, seconds) - useTimeControlChoice.applyControl. */
    applyControl: (baseMinutes: number, incSeconds: number) => void;
    /** The time control the board has now. */
    baseMinutes: number;
    incSeconds: number;
    /** Starts the bot game of the tournament. */
    start: (game: TournamentGameStart) => void;
    /** Clears the route intent, so it is taken once. */
    takeIntent: () => void;
}

/** The tournament and the tournament game the game on the board belongs to. */
export interface TournamentGameLink {
    tournamentId: number | null;
    tournamentGameId: number | null;
    setLink: (tournamentId: number | null, tournamentGameId: number | null) => void;
}

export function useTournamentGameStart(options: TournamentGameStartOptions): TournamentGameLink {
    const {intent, boardFree, applyControl, baseMinutes, incSeconds, start, takeIntent} = options;
    // A tournament game waiting until its time control is applied (the first effect sets it, the second starts it).
    const [pending, setPending] = useState<TournamentGameStart | null>(null);
    const [tournamentId, setTournamentId] = useState<number | null>(null);
    const [tournamentGameId, setTournamentGameId] = useState<number | null>(null);
    const setLink = useCallback((tournament: number | null, game: number | null) => {
        setTournamentId(tournament);
        setTournamentGameId(game);
    }, []);

    useRouteIntent(intent, (game) => {
        if (!boardFree) return NOT_NOW;
        applyControl(game.baseTimeMs / 60000, game.incrementMs / 1000);
        setPending(game);
    }, takeIntent);
    useEffect(() => {
        if (!pending || !tournamentControlApplied(pending, baseMinutes, incSeconds)) return;
        start(pending);
        setLink(pending.tournamentId, pending.gameId);
        setPending(null);
    }, [pending, baseMinutes, incSeconds]); // eslint-disable-line react-hooks/exhaustive-deps -- starts once the applied time control matches

    return {tournamentId, tournamentGameId, setLink};
}
