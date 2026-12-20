// --- FILE: frontend/src/components/nav/__tests__/TournamentTabs.test.tsx ---
// The menu sections (Play since task 48.24, every group of six pages or more since the owner decision of 16.12.2026) and
// the tournament tab strip (task 48.24, step 2; owner decision 16.12.2026): the pure
// split of the menu (sectionsOf, tournamentTabs) and what a player sees - headings in the Play dropdown, the strip on the
// four tournament pages with the current one marked and the width of the page under it, no strip on other pages.
import {fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {MainNav} from '../MainNav';
import {TournamentTabs} from '../TournamentTabs';
import {NAV_GROUPS, sectionsOf, tournamentTabs, visibleItems} from '../navGroups';
import {TOURNAMENT_PAGE_WIDTH} from '../pageWidths';

const play = NAV_GROUPS.find((group) => group.id === 'play')!;
const SIGNED_IN = {signedIn: true, kidMode: false, features: {customEvents: true}};

describe('the Play menu sections', () => {
    it('three sections in order: play now, tournaments (people, then bots), other modes', () => {
        const sections = sectionsOf(visibleItems(play, SIGNED_IN));
        expect(sections.map((section) => section.id)).toEqual(['now', 'tournaments', 'other']);
        expect(sections[1].items.map((item) => item.to)).toEqual(['/arenas', '/events', '/tournaments', '/time-machine']);
        expect(sections[2].items.map((item) => item.to)).toEqual(['/play/960', '/correspondence', '/simuls', '/masters']);
    });

    it('a short group (watch, tools) is one run without a heading', () => {
        for (const id of ['watch', 'tools']) {
            const group = NAV_GROUPS.find((item) => item.id === id)!;
            expect(sectionsOf(group.items).map((section) => section.id)).toEqual([null]);
        }
    });

    it('every group of six pages or more has headings; its overview page stands last without one (owner, 16.12)', () => {
        const ids = (groupId: string) => sectionsOf(NAV_GROUPS.find((group) => group.id === groupId)!.items)
            .map((section) => section.id);
        expect(ids('puzzles')).toEqual(['practice', 'puzzlesDaily', 'defence']);
        expect(ids('learn')).toEqual(['courses', 'masters', null]);
        expect(ids('train')).toEqual(['trainDaily', 'level', null]);
        expect(ids('community')).toEqual(['rankings', 'together', null]);
        for (const group of NAV_GROUPS.filter((item) => item.items.length >= 6)) {
            expect(group.items[0].section, group.id).toBeDefined();
        }
    });

    it('the School overview is "All lessons" below a rule, not a second "School"', () => {
        render(<MemoryRouter><MainNav signedIn kidMode={false}/></MemoryRouter>);
        fireEvent.click(screen.getByTestId('nav-group-learn'));
        const panel = screen.getByTestId('nav-panel-learn');
        expect(within(panel).getByTestId('nav-section-courses')).toBeTruthy();
        expect(within(panel).getByTestId('nav-section-rule')).toBeTruthy();
        const items = within(panel).getAllByRole('menuitem').map((item) => item.textContent);
        expect(items.at(-1)).toBe('All lessons');
        expect(items).not.toContain('School');
    });

    it('the tab sides: arenas and player tournaments with people, bot tournaments and the time machine with bots', () => {
        const tabs = tournamentTabs(SIGNED_IN);
        expect(tabs.people.map((item) => item.to)).toEqual(['/arenas', '/events']);
        expect(tabs.bots.map((item) => item.to)).toEqual(['/tournaments', '/time-machine']);
        expect(tournamentTabs({signedIn: true, kidMode: false}).people.map((item) => item.to)).toEqual(['/arenas']);
    });

    it('the Play dropdown shows each section under its heading', () => {
        render(<MemoryRouter><MainNav signedIn kidMode={false}/></MemoryRouter>);
        fireEvent.click(screen.getByTestId('nav-group-play'));
        const panel = screen.getByTestId('nav-panel-play');
        expect(within(panel).getByRole('group', {name: 'Play now'})).toHaveTextContent('New game');
        const tournaments = within(panel).getByRole('group', {name: 'Tournaments'});
        expect(within(tournaments).getAllByRole('menuitem').map((item) => item.textContent))
            .toEqual(['Arenas', 'Tournaments with bots', 'Time machine']);
        expect(within(panel).getByRole('group', {name: 'Other modes'})).toHaveTextContent('Chess960');
    });
});

describe('TournamentTabs', () => {
    const renderAt = (path: string) => render(
        <MemoryRouter initialEntries={[path]}><TournamentTabs signedIn kidMode={false}/></MemoryRouter>);

    it('on a tournament page both sides are one click away and the current page is marked', () => {
        renderAt('/time-machine');
        const people = screen.getByTestId('tournament-tabs-people');
        expect(people).toHaveTextContent('With people');
        expect(within(people).getByRole('link', {name: 'Arenas'})).toHaveAttribute('href', '/arenas');
        const bots = screen.getByTestId('tournament-tabs-bots');
        expect(within(bots).getByRole('link', {name: 'Time machine'})).toHaveAttribute('aria-current', 'page');
        expect(within(bots).getByRole('link', {name: 'Tournaments with bots'})).not.toHaveAttribute('aria-current');
    });

    it('the strip takes the width of the page under it, so it lines up with that page on a wide screen', () => {
        // /events joins the strip only when the site turns player tournaments on (not in this render)
        for (const path of ['/arenas', '/tournaments', '/time-machine']) {
            const {unmount} = renderAt(path);
            const strip = screen.getByTestId('tournament-tabs');
            for (const cls of TOURNAMENT_PAGE_WIDTH[path].split(' ')) expect(strip, path).toHaveClass(cls);
            unmount();
        }
        // every page of the strip has its width (a new tab page without one would fall back to the narrow strip)
        const pages = [...tournamentTabs(SIGNED_IN).people, ...tournamentTabs(SIGNED_IN).bots].map((item) => item.to);
        expect(pages.filter((path) => !TOURNAMENT_PAGE_WIDTH[path])).toEqual([]);
    });

    it('no strip on other pages, an arena\'s own page included', () => {
        renderAt('/arenas/12');
        expect(screen.queryByTestId('tournament-tabs')).toBeNull();
    });
});
