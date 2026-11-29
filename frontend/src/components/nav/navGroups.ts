// Header menu groups (owner decision 28.11.2026, docs/research/navigation-benchmark.md): seven sections by the player's
// goal - Play, Puzzles, School, Trainers, Watch, Community, Tools - each a dropdown with its pages, the way Lichess and
// Chess.com group theirs. Before, the header had seven flat links and thirteen pages were reachable only from inside other
// pages; every page of the site now has a place here. "Chess legends" (the champions) is a School page since 29.11,
// not a header menu of its own. A new page is a new item in a group, not a new link in App.tsx.
// Pure data without network or state; drawn by MainNav.tsx (desktop dropdowns and the mobile panel).

import type {LucideIcon} from 'lucide-react';
import {Dumbbell, Eye, GraduationCap, Puzzle, Swords, Users, Wrench} from 'lucide-react';
import type {MessageKey} from '../../i18n';
import type {Mode} from '../puzzles/puzzleModes';

/** One page in a group. */
export interface NavItem {
    /** Route of the page. */
    to: string;
    /** Label key. */
    label: MessageKey;
    /** Route state for a page that opens in a given mode (the puzzle page reads {mode}, as from the daily workout). */
    state?: { mode: Mode };
    /** Shown only to a signed-in player (the page has nothing for a guest). */
    signedIn?: boolean;
    /** Hidden in kid mode (feed and messages, src/services/kid_mode.py). */
    noKid?: boolean;
}

/** A header group: its button, its icon and its pages in display order. */
export interface NavGroup {
    id: 'play' | 'puzzles' | 'learn' | 'train' | 'watch' | 'community' | 'tools';
    label: MessageKey;
    icon: LucideIcon;
    /** The group is marked active on these route prefixes ("/" only on the home page itself). */
    prefixes: string[];
    items: NavItem[];
}

/** The header groups in display order. */
export const NAV_GROUPS: NavGroup[] = [
    {
        id: 'play', label: 'nav.groups.play', icon: Swords,
        prefixes: ['/', '/tournaments', '/arenas', '/conferences', '/time-machine', '/masters', '/play/960', '/correspondence', '/simuls'],
        items: [
            {to: '/', label: 'nav.items.newGame'},
            {to: '/tournaments', label: 'nav.items.tournaments'},
            {to: '/arenas', label: 'nav.items.arenas'},
            {to: '/time-machine', label: 'nav.items.timeMachine'},
            {to: '/masters', label: 'nav.items.masters'},
            {to: '/play/960', label: 'nav.items.chess960'},
            {to: '/correspondence', label: 'nav.items.correspondence', signedIn: true},
            {to: '/simuls', label: 'nav.items.simuls', signedIn: true},
        ],
    },
    {
        id: 'puzzles', label: 'nav.groups.puzzles', icon: Puzzle,
        prefixes: ['/puzzles'],
        items: [
            {to: '/puzzles', label: 'puzzles.modes.rated', state: {mode: 'rated'}},
            {to: '/puzzles', label: 'puzzles.modes.daily', state: {mode: 'daily'}},
            {to: '/puzzles', label: 'puzzles.modes.timed', state: {mode: 'timed'}, signedIn: true},
            {to: '/puzzles', label: 'puzzles.modes.themes', state: {mode: 'themes'}},
            {to: '/puzzles', label: 'puzzles.modes.defense', state: {mode: 'defense'}, signedIn: true},
            {to: '/puzzles', label: 'puzzles.modes.save', state: {mode: 'save'}},
            {to: '/puzzles', label: 'puzzles.modes.personal', state: {mode: 'personal'}, signedIn: true},
        ],
    },
    {
        id: 'learn', label: 'nav.groups.learn', icon: GraduationCap,
        prefixes: ['/learn', '/guess', '/champions'],
        items: [
            {to: '/learn/course', label: 'nav.items.course'},
            {to: '/learn/basics', label: 'nav.items.basics'},
            {to: '/learn/mates', label: 'nav.items.mates'},
            {to: '/learn/endgames', label: 'nav.items.endgames'},
            {to: '/learn/classics', label: 'nav.items.classics'},
            {to: '/guess', label: 'nav.items.guess'},
            {to: '/champions', label: 'nav.legends'},
            {to: '/learn', label: 'learn.title'},
        ],
    },
    {
        id: 'train', label: 'nav.groups.train', icon: Dumbbell,
        prefixes: ['/train', '/workout', '/programs', '/exam', '/repertoire'],
        items: [
            {to: '/workout', label: 'nav.items.workout'},
            {to: '/programs', label: 'nav.items.programs'},
            {to: '/exam', label: 'nav.items.exam'},
            {to: '/repertoire', label: 'nav.items.repertoire'},
            {to: '/train/games', label: 'nav.items.coachGames'},
            {to: '/train', label: 'nav.items.allTrainers'},
        ],
    },
    {
        id: 'watch', label: 'nav.groups.watch', icon: Eye,
        prefixes: ['/watch', '/library'],
        items: [
            {to: '/watch', label: 'nav.items.liveGames'},
            {to: '/library', label: 'nav.items.library'},
        ],
    },
    {
        id: 'community', label: 'nav.groups.community', icon: Users,
        prefixes: ['/leaderboard', '/teams', '/clubs', '/feed', '/messages', '/support'],
        items: [
            {to: '/leaderboard', label: 'nav.items.leaderboard'},
            {to: '/conferences', label: 'nav.items.conferences'},
            {to: '/teams', label: 'nav.items.teams'},
            {to: '/clubs', label: 'nav.items.clubs'},
            {to: '/feed', label: 'nav.items.feed', signedIn: true, noKid: true},
            {to: '/messages', label: 'nav.items.messages', signedIn: true, noKid: true},
            {to: '/support', label: 'nav.items.support'},
        ],
    },
    {
        id: 'tools', label: 'nav.groups.tools', icon: Wrench,
        prefixes: ['/tools', '/import', '/study'],
        items: [
            {to: '/tools', label: 'nav.items.analysis'},
            {to: '/import', label: 'nav.items.importGames', signedIn: true},
            {to: '/study', label: 'nav.items.study', signedIn: true},
        ],
    },
];

/** The items a viewer sees: pages for signed-in players are hidden from a guest, feed and messages from kid mode. */
export function visibleItems(group: NavGroup, viewer: { signedIn: boolean; kidMode: boolean }): NavItem[] {
    return group.items.filter((item) => (!item.signedIn || viewer.signedIn) && (!item.noKid || !viewer.kidMode));
}

/** Whether a group holds the current page: "/" matches only the home page, other prefixes match their sub-pages too. */
export function isGroupActive(group: NavGroup, pathname: string): boolean {
    return group.prefixes.some((prefix) => (prefix === '/' ? pathname === '/' : pathname === prefix
        || pathname.startsWith(`${prefix}/`)));
}
