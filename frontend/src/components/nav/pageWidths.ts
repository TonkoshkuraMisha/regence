// --- FILE: frontend/src/components/nav/pageWidths.ts ---
// The content width of the four tournament pages (owner decision 16.12.2026, task 48.24), in one place: each page's
// container and the tab strip above it (TournamentTabs) read the same classes, so the strip lines up with the page under
// it at every screen width. The arenas list widens on a large screen (its tables have room to breathe); the events and
// time-machine pages keep their reading width; /tournaments is the shared Page frame at its default width and margins
// (ui/Page.tsx: max-w-6xl, sm:px-4), so its entry repeats them. Plain class strings, so Tailwind finds them.
export const TOURNAMENT_PAGE_WIDTH: Record<string, string> = {
    '/arenas': 'max-w-4xl xl:max-w-7xl',
    '/events': 'max-w-4xl',
    '/tournaments': 'max-w-6xl sm:px-4',
    '/time-machine': 'max-w-5xl',
};
