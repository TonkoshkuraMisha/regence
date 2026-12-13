// --- FILE: frontend/src/components/chessboard/hooks/useBotDirectory.ts ---
// What the game page knows about the bots (moved out of Chessboard.tsx, task 48.13):
// - the bot catalog (GET /bots/catalog, services/botCatalog.ts), read once when the board opens: the whole catalog (for
//   recommending the next opponent, task 11.5), the measured strength of historical bots (calibration by matches) and their
//   strength from games against people (task 32.1). On failure the declared ratings remain;
// - the bots' memory of the player (GET /bots/rivalry, task 32.2): read when the board opens and again after every saved
//   bot game (savedBotGameId changes). A guest has no rivalry.

import {useEffect, useState} from 'react';
import {fetchBotCatalog, fetchRivalry} from '../../../services/botCatalog';
import type {BotCatalog, BotRival} from '../../../services/botCatalog';
import {getToken} from '../../../services/authToken';
import {quietFailure} from '../../../services/failures';

export interface BotDirectory {
    botCatalog: BotCatalog | null;
    /** Bot id -> rating measured by matches (only the measured ones). */
    measuredBotRatings: Record<string, number>;
    /** Bot id -> rating and games from games against people (only those with games). */
    liveBotStrength: Record<string, { rating: number; games: number }>;
    /** Bot id -> what the bot remembers of the player. */
    botRivals: Record<string, BotRival>;
}

/** The catalog and the rivalry; savedBotGameId - the last saved bot game, the rivalry is re-read after it. */
export function useBotDirectory(savedBotGameId: unknown): BotDirectory {
    const [botCatalog, setBotCatalog] = useState<BotCatalog | null>(null);
    const [measuredBotRatings, setMeasuredBotRatings] = useState<Record<string, number>>({});
    const [liveBotStrength, setLiveBotStrength] = useState<Record<string, { rating: number; games: number }>>({});
    const [botRivals, setBotRivals] = useState<Record<string, BotRival>>({});

    useEffect(() => {
        fetchBotCatalog()
            .then((catalog) => {
                setBotCatalog(catalog);
                setMeasuredBotRatings(Object.fromEntries(
                    catalog.historical.filter((h) => h.measured).map((h) => [h.id, h.rating]),
                ));
                setLiveBotStrength(Object.fromEntries(catalog.historical.flatMap((h) => (h.live && h.live.games > 0
                    ? [[h.id, {rating: h.live.rating, games: h.live.games}]] : []))));
            })
            .catch(quietFailure('bot strengths'));
    }, []);

    useEffect(() => {
        const token = getToken();
        if (!token) return;
        fetchRivalry(token).then((list) => setBotRivals(Object.fromEntries(list.map((r) => [r.bot_id, r]))))
            .catch(quietFailure('bot rivalry'));
    }, [savedBotGameId]);

    return {botCatalog, measuredBotRatings, liveBotStrength, botRivals};
}
