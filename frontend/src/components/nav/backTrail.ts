// --- FILE: frontend/src/components/nav/backTrail.ts ---
// Where "back" leads from a page (owner rule of 13.12.2026: a player can always go back - no page is a dead end). Pure
// rules, no React: BackBar.tsx shows the result under the header on every page that is not itself a menu entry.
// - A menu page (NAV_GROUPS) has no back link: the menu is the way out.
// - A nested page goes to its nearest ancestor that is a menu page: /events/12 -> /events, /learn/mates/fork ->
//   /learn/mates, /train/games/room/AB12 -> /train/games. The link is named after that page (its menu label).
// - A few pages live under a path that is not their parent page (PARENT_OVERRIDES): a profile goes to the leaderboard.
// - A one-level page outside the menu (settings, rules, help, ...) goes home.
// - A page may name a closer place itself (BackTarget from useBackOverride): an arena of a player tournament goes back to
//   the tournament page, not to the list of arenas.
// Data: the menu (navGroups.ts): every parent page is a menu entry.

import type {MessageKey} from '../../i18n';
import {NAV_GROUPS, pageLabelKey} from './navGroups';

/** Where the back link leads and how it is named. */
export interface BackTarget {
    to: string;
    label: MessageKey;
}

/** Pages whose parent is not the path above them: [path pattern, parent page]. */
const PARENT_OVERRIDES: ReadonlyArray<readonly [RegExp, string]> = [
    [/^\/profile\/[^/]+$/, '/leaderboard'],
    [/^\/challenge\/[^/]+$/, '/'],
];

/** The label of the home page link. */
const HOME_LABEL: MessageKey = 'nav.back.home';

function menuPaths(): Set<string> {
    return new Set(NAV_GROUPS.flatMap((group) => group.items.map((item) => item.to)));
}

function labelOf(path: string): MessageKey {
    return path === '/' ? HOME_LABEL : (pageLabelKey(path) ?? HOME_LABEL);
}

/** The back link of a page; null - the page is a menu entry (or home) and needs none. */
export function backTarget(pathname: string): BackTarget | null {
    const path = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname;
    const menu = menuPaths();
    if (path === '/' || menu.has(path)) return null;
    for (const [pattern, parent] of PARENT_OVERRIDES) {
        if (pattern.test(path)) return {to: parent, label: labelOf(parent)};
    }
    const segments = path.split('/').filter(Boolean);
    for (let length = segments.length - 1; length > 0; length -= 1) {
        const candidate = `/${segments.slice(0, length).join('/')}`;
        if (menu.has(candidate)) return {to: candidate, label: labelOf(candidate)};
    }
    return {to: '/', label: HOME_LABEL};
}
