// --- FILE: frontend/src/components/chessboard/hooks/useSideTabs.ts ---
// The board's right-column tabs (owner's plan 18.11; task 48.13, step 6 - moved out of Chessboard.tsx unchanged): which
// tab is shown among the ones available now, the coach tab opening by itself on a blunder warning and closing back to the
// moves once answered, and the number of chat messages that arrived while the chat tab was closed. Which tabs exist is the
// pure availableSideTabs (step 31): moves always; chat in one's own game against a human; coach off a human game; x-ray
// when xrayAllowed.

import {useEffect, useRef, useState} from 'react';

export type SideTab = 'moves' | 'chat' | 'coach' | 'xray';

/** Where the board is: one's own PvP game id, watching someone's game, a bot game and how it counts, the coach. */
export interface BoardSituation {
    gameId: number | null;
    spectating: boolean;
    botGame: boolean;
    /** A ladder or tournament bot game: the server counts it, so no engine help (CLAUDE.md, fair play). */
    countedBotGame: boolean;
    coachOn: boolean;
    /** The player of a correspondence game or a simul board: an own game against a person, with no live chat (48.36). */
    correspondencePlayer?: boolean;
}

/**
 * The board x-ray (task 12.1) is allowed to a spectator, on the free board and in a casual bot game with the coach on -
 * never in one's own game against a human (live or correspondence) or a counted (ladder, tournament) bot game.
 */
export function xrayAllowed(s: BoardSituation): boolean {
    return s.spectating || (!s.gameId && !s.correspondencePlayer && (!s.botGame || (s.coachOn && !s.countedBotGame)));
}

/**
 * The right column's tabs now (owner's plan 18.11): the moves always, the chat in one's own game against a human (a
 * spectator sees the chat outside the tabs), the coach off a game against a human, the x-ray when allowed.
 */
export function availableSideTabs(s: BoardSituation): SideTab[] {
    const ownPvp = Boolean(s.gameId) && !s.spectating;
    return [
        'moves',
        ...(ownPvp ? ['chat' as const] : []),
        ...(!s.gameId && !s.correspondencePlayer && !s.spectating ? ['coach' as const] : []),
        ...(xrayAllowed(s) ? ['xray' as const] : []),
    ];
}

export interface SideTabs {
    /** The tab on screen: the chosen one while it is available, otherwise the moves. */
    shownTab: SideTab;
    /** The player's choice of a tab. */
    selectTab: (tab: SideTab) => void;
    /** Chat messages not seen yet (they came while the chat tab was not shown). */
    chatUnread: number;
}

/**
 * available - the tabs that exist now; coachWarning - the coach waits for an answer to a blunder warning (only a warning
 * opens the tab: the background check of every move must not, or the column would blink on each move); chatCount - the
 * game chat's message count.
 */
export function useSideTabs(available: readonly SideTab[], coachWarning: boolean, chatCount: number): SideTabs {
    const [sideTab, setSideTab] = useState<SideTab>('moves');
    const shownTab: SideTab = available.includes(sideTab) ? sideTab : 'moves';
    // A tab that disappeared (a game started, the x-ray got locked) is forgotten, so it does not pop back by itself
    // when the game ends.
    useEffect(() => {
        if (shownTab !== sideTab) setSideTab(shownTab);
    }, [shownTab, sideTab]);
    // A coach blunder warning cannot be missed: the "Coach" tab opens by itself, and when the player has answered
    // ("keep the move" or "take back"), the column returns to the moves, unless the player opened it themselves.
    const coachOpenedItself = useRef(false);
    useEffect(() => {
        if (coachWarning) {
            setSideTab((current) => {
                if (current !== 'coach') coachOpenedItself.current = true;
                return 'coach';
            });
        } else if (coachOpenedItself.current) {
            coachOpenedItself.current = false;
            setSideTab('moves');
        }
    }, [coachWarning]);
    // Unread chat messages are a number on the tab while it is closed.
    const [chatSeen, setChatSeen] = useState(0);
    useEffect(() => {
        if (shownTab === 'chat') setChatSeen(chatCount);
    }, [shownTab, chatCount]);
    return {shownTab, selectTab: setSideTab, chatUnread: Math.max(0, chatCount - chatSeen)};
}
