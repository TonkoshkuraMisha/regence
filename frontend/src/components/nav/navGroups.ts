// Header menu groups (owner decision 28.11.2026, docs/RESEARCH.md#navigation-benchmark-where-things-live-on-other-chess-sites-and-on-ours): seven sections by the player's
// goal - Play, Puzzles, School, Trainers, Watch, Community, Tools - each a dropdown with its pages, the way Lichess and
// Chess.com group theirs. Before, the header had seven flat links and thirteen pages were reachable only from inside other
// pages; every page of the site now has a place here. "Chess legends" (the champions) is a School page since 29.11,
// not a header menu of its own. A new page is a new item in a group, not a new link in App.tsx.
// Every group and every page carries a colour glyph of our own set (owner request 30.11.2026, ui/glyphs/glyphArt.tsx), so
// the picture says what lies behind an entry before its label is read.
// The Play group has three sections (task 48.24, owner decision 16.12.2026, docs/owner-decisions section 21): "Play now",
// "Tournaments" (with people - arenas and player tournaments; with bots - bot tournaments and the time machine) and "Other
// modes". Every page keeps its address; only the order and the headings changed. The tournament pages share a tab strip
// with the same two sides (TournamentTabs.tsx, built from the `tab` of these items).
// Every group of six pages or more has headings since 16.12.2026 (owner decision, option "a": the Play group alone had
// them, which read as asymmetric): Puzzles - Practice, Every day, Defence; School - Courses, Masters; Trainers - Every
// day, Your level; Community - Rankings, Together. A group's own overview page ("All lessons", "All trainers", "Support
// the project") stands last without a heading, below a rule. Watch (2 pages) and Tools (3) stay plain lists: a heading
// over two rows is noise.
// Pure data without network or state; drawn by MainNav.tsx (desktop dropdowns and the mobile panel).

import type {GlyphName} from '../ui/glyphs/glyphArt';
import type {MessageKey} from '../../i18n';
import {MODE_GLYPHS} from '../puzzles/puzzleModes';
import type {Mode} from '../puzzles/puzzleModes';

/** One page in a group. */
export interface NavItem {
    /** Route of the page. */
    to: string;
    /** Label key. */
    label: MessageKey;
    /** Colour glyph shown before the label. */
    glyph: GlyphName;
    /**
     * Route state for a page that opens in a given mode: the puzzle page reads {mode} (as from the daily workout), the
     * board {newGame} - the New game window open at once (chessboard/routeIntent.ts).
     */
    state?: { mode: Mode } | { newGame: true };
    /** Shown only to a signed-in player (the page has nothing for a guest). */
    signedIn?: boolean;
    /** Hidden in kid mode (feed and messages, src/services/kid_mode.py). */
    noKid?: boolean;
    /** Shown only while the server has the feature switched on (GET /beta/config; custom tournaments, sprint 47). */
    feature?: keyof NavFeatures;
    /** The heading the item stands under in its group; none - no heading (a plain group, or the overview page at its end). */
    section?: NavSectionId;
    /** A tournament page: the side of the tournament tab strip it belongs to (TournamentTabs.tsx). */
    tab?: TournamentSide;
}

/** The sections of the menu groups (Play since task 48.24, the other groups of six or more pages since 16.12.2026). */
export type NavSectionId = 'now' | 'tournaments' | 'other' | 'practice' | 'puzzlesDaily' | 'defence' | 'courses'
    | 'masters' | 'trainDaily' | 'level' | 'rankings' | 'together';

/** The heading of each section. */
export const NAV_SECTION_LABELS: Record<NavSectionId, MessageKey> = {
    now: 'nav.sections.now',
    tournaments: 'nav.sections.tournaments',
    other: 'nav.sections.other',
    practice: 'nav.sections.practice',
    puzzlesDaily: 'nav.sections.everyDay',
    defence: 'nav.sections.defence',
    courses: 'nav.sections.courses',
    masters: 'nav.sections.masters',
    trainDaily: 'nav.sections.everyDay',
    level: 'nav.sections.level',
    rankings: 'nav.sections.rankings',
    together: 'nav.sections.together',
};

/** The two sides of the tournaments: against people, against bots. */
export type TournamentSide = 'people' | 'bots';

/** Features the server may have switched off: their pages stay out of the menu until then. */
export interface NavFeatures {
    customEvents: boolean;
}

/** Who looks at the menu: signed in or not, kid mode, the server's switched-on features. */
export interface NavViewer {
    signedIn: boolean;
    kidMode: boolean;
    features?: Partial<NavFeatures>;
}

/** A header group: its button, its glyph and its pages in display order. */
export interface NavGroup {
    id: 'play' | 'puzzles' | 'learn' | 'train' | 'watch' | 'community' | 'tools';
    label: MessageKey;
    /** Colour glyph of the group: in the header (where the label does not fit) and in the mobile panel. */
    glyph: GlyphName;
    /** The group is marked active on these route prefixes ("/" only on the home page itself). */
    prefixes: string[];
    items: NavItem[];
}

/** The header groups in display order. */
export const NAV_GROUPS: NavGroup[] = [
    {
        id: 'play', label: 'nav.groups.play', glyph: 'knight',
        prefixes: ['/', '/tournaments', '/events', '/arenas', '/conferences', '/time-machine', '/masters', '/play/960', '/correspondence',
            '/simuls'],
        items: [
            {to: '/', label: 'nav.items.newGame', glyph: 'newGame', section: 'now', state: {newGame: true}},
            {to: '/arenas', label: 'nav.items.arenas', glyph: 'arena', section: 'tournaments', tab: 'people'},
            {to: '/events', label: 'nav.items.events', glyph: 'calendar', feature: 'customEvents', section: 'tournaments', tab: 'people'},
            {to: '/tournaments', label: 'nav.items.tournaments', glyph: 'trophy', section: 'tournaments', tab: 'bots'},
            {to: '/time-machine', label: 'nav.items.timeMachine', glyph: 'hourglass', section: 'tournaments', tab: 'bots'},
            {to: '/play/960', label: 'nav.items.chess960', glyph: 'shuffle', section: 'other'},
            {to: '/correspondence', label: 'nav.items.correspondence', glyph: 'envelope', signedIn: true, section: 'other'},
            {to: '/simuls', label: 'nav.items.simuls', glyph: 'simul', signedIn: true, section: 'other'},
            {to: '/masters', label: 'nav.items.masters', glyph: 'portrait', section: 'other'},
        ],
    },
    {
        id: 'puzzles', label: 'nav.groups.puzzles', glyph: 'burst',
        prefixes: ['/puzzles'],
        items: [
            {to: '/puzzles', label: 'puzzles.modes.rated', glyph: MODE_GLYPHS.rated, state: {mode: 'rated'}, section: 'practice'},
            {to: '/puzzles', label: 'puzzles.modes.timed', glyph: MODE_GLYPHS.timed, state: {mode: 'timed'}, signedIn: true, section: 'practice'},
            {to: '/puzzles', label: 'puzzles.modes.themes', glyph: MODE_GLYPHS.themes, state: {mode: 'themes'}, section: 'practice'},
            {to: '/puzzles/books', label: 'nav.items.puzzleBooks', glyph: 'books', signedIn: true, section: 'practice'},
            {to: '/puzzles', label: 'puzzles.modes.daily', glyph: MODE_GLYPHS.daily, state: {mode: 'daily'}, section: 'puzzlesDaily'},
            {to: '/puzzles', label: 'puzzles.modes.personal', glyph: MODE_GLYPHS.personal, state: {mode: 'personal'}, signedIn: true, section: 'puzzlesDaily'},
            {to: '/puzzles', label: 'puzzles.modes.defense', glyph: MODE_GLYPHS.defense, state: {mode: 'defense'}, signedIn: true, section: 'defence'},
            {to: '/puzzles', label: 'puzzles.modes.save', glyph: MODE_GLYPHS.save, state: {mode: 'save'}, section: 'defence'},
        ],
    },
    {
        id: 'learn', label: 'nav.groups.learn', glyph: 'chalkboard',
        prefixes: ['/learn', '/guess', '/champions'],
        items: [
            {to: '/learn/course', label: 'nav.items.course', glyph: 'books', section: 'courses'},
            {to: '/learn/basics', label: 'nav.items.basics', glyph: 'block', section: 'courses'},
            {to: '/learn/mates', label: 'nav.items.mates', glyph: 'mate', section: 'courses'},
            {to: '/learn/endgames', label: 'nav.items.endgames', glyph: 'finish', section: 'courses'},
            {to: '/learn/classics', label: 'nav.items.classics', glyph: 'scroll', section: 'masters'},
            {to: '/guess', label: 'nav.items.guess', glyph: 'thought', section: 'masters'},
            {to: '/champions', label: 'nav.legends', glyph: 'laurel', section: 'masters'},
            {to: '/learn', label: 'nav.items.allLessons', glyph: 'chalkboard'},
        ],
    },
    {
        id: 'train', label: 'nav.groups.train', glyph: 'stairs',
        prefixes: ['/train', '/workout', '/programs', '/exam', '/repertoire'],
        items: [
            {to: '/workout', label: 'nav.items.workout', glyph: 'clipboard', section: 'trainDaily'},
            {to: '/programs', label: 'nav.items.programs', glyph: 'map', section: 'trainDaily'},
            {to: '/exam', label: 'nav.items.exam', glyph: 'exam', section: 'level'},
            {to: '/repertoire', label: 'nav.items.repertoire', glyph: 'tree', section: 'level'},
            {to: '/train/games', label: 'nav.items.coachGames', glyph: 'whistle', section: 'level'},
            {to: '/train/mating', label: 'nav.items.matingTechnique', glyph: 'finish', section: 'level'},
            {to: '/train', label: 'nav.items.allTrainers', glyph: 'stairs'},
        ],
    },
    {
        id: 'watch', label: 'nav.groups.watch', glyph: 'screen',
        prefixes: ['/watch', '/library'],
        items: [
            {to: '/watch', label: 'nav.items.liveGames', glyph: 'screen'},
            {to: '/library', label: 'nav.items.library', glyph: 'shelf'},
        ],
    },
    {
        id: 'community', label: 'nav.groups.community', glyph: 'pawns',
        prefixes: ['/leaderboard', '/teams', '/clubs', '/friends', '/feed', '/messages', '/support'],
        items: [
            {to: '/leaderboard', label: 'nav.items.leaderboard', glyph: 'ranking', section: 'rankings'},
            {to: '/conferences', label: 'nav.items.conferences', glyph: 'flags', section: 'rankings'},
            {to: '/teams', label: 'nav.items.teams', glyph: 'crest', section: 'together'},
            {to: '/clubs', label: 'nav.items.clubs', glyph: 'clubhouse', section: 'together'},
            {to: '/friends', label: 'nav.items.friends', glyph: 'portrait', signedIn: true, section: 'together'},
            {to: '/feed', label: 'nav.items.feed', glyph: 'feed', signedIn: true, noKid: true, section: 'together'},
            {to: '/messages', label: 'nav.items.messages', glyph: 'bubble', signedIn: true, noKid: true, section: 'together'},
            {to: '/support', label: 'nav.items.support', glyph: 'heart'},
        ],
    },
    {
        id: 'tools', label: 'nav.groups.tools', glyph: 'toolbox',
        prefixes: ['/tools', '/import', '/study'],
        items: [
            {to: '/tools', label: 'nav.items.analysis', glyph: 'magnifier'},
            {to: '/import', label: 'nav.items.importGames', glyph: 'importGames', signedIn: true},
            {to: '/study', label: 'nav.items.study', glyph: 'study', signedIn: true},
        ],
    },
];

/**
 * The items a viewer sees: pages for signed-in players are hidden from a guest, feed and messages from kid mode, and a
 * page whose feature the server has not switched on from everyone.
 */
export function visibleItems(group: NavGroup, viewer: NavViewer): NavItem[] {
    return group.items.filter((item) => (!item.signedIn || viewer.signedIn) && (!item.noKid || !viewer.kidMode)
        && (!item.feature || viewer.features?.[item.feature] === true));
}

/** A run of items under one heading (null - a group without headings). */
export interface NavSection {
    id: NavSectionId | null;
    items: NavItem[];
}

/** The items split by their headings, in order: a new run starts where the section changes. */
export function sectionsOf(items: NavItem[]): NavSection[] {
    const runs: NavSection[] = [];
    for (const item of items) {
        const id = item.section ?? null;
        const last = runs.at(-1);
        if (last && last.id === id) last.items.push(item);
        else runs.push({id, items: [item]});
    }
    return runs;
}

/** The tournament pages a viewer sees, by side (the tab strip of TournamentTabs.tsx). */
export function tournamentTabs(viewer: NavViewer): Record<TournamentSide, NavItem[]> {
    const play = NAV_GROUPS.find((group) => group.id === 'play');
    const items = play ? visibleItems(play, viewer) : [];
    return {people: items.filter((item) => item.tab === 'people'), bots: items.filter((item) => item.tab === 'bots')};
}

/** Whether a group holds the current page: "/" matches only the home page, other prefixes match their sub-pages too. */
export function isGroupActive(group: NavGroup, pathname: string): boolean {
    return group.prefixes.some((prefix) => (prefix === '/' ? pathname === '/' : pathname === prefix
        || pathname.startsWith(`${prefix}/`)));
}

/**
 * The label key of the page at a path, for the browser tab title (task 48.11): the menu item whose route is the path or
 * its longest prefix (a sub-page such as /learn/mates/back-rank takes its section's name), else the group that holds the
 * path; null - no page of the menu (the title is then the site name alone).
 */
export function pageLabelKey(pathname: string): MessageKey | null {
    const path = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname;
    let best: NavItem | null = null;
    for (const group of NAV_GROUPS) {
        for (const item of group.items) {
            const matches = item.to === '/' ? path === '/' : path === item.to || path.startsWith(`${item.to}/`);
            if (matches && (!best || item.to.length > best.to.length)) best = item;
        }
    }
    if (best) return best.label;
    return NAV_GROUPS.find((group) => isGroupActive(group, path))?.label ?? null;
}
