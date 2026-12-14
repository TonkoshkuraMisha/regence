// --- FILE: frontend/src/components/chessboard/hooks/useSideTabs.ts ---
// The board's right-column tabs (owner's plan 18.11; task 48.13, step 6 - moved out of Chessboard.tsx unchanged): which
// tab is shown among the ones available now, the coach tab opening by itself on a blunder warning and closing back to the
// moves once answered, and the number of chat messages that arrived while the chat tab was closed. The available tabs
// come from Chessboard (moves always; chat in one's own game against a human; coach off a human game; x-ray when allowed).

import {useEffect, useRef, useState} from 'react';

export type SideTab = 'moves' | 'chat' | 'coach' | 'xray';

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
