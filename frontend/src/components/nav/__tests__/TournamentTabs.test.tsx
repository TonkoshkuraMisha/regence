// --- FILE: frontend/src/components/nav/__tests__/TournamentTabs.test.tsx ---
// The Play menu in three sections and the tournament tab strip (task 48.24, step 2; owner decision 16.12.2026): the pure
// split of the menu (sectionsOf, tournamentTabs) and what a player sees - headings in the Play dropdown, the strip on the
// four tournament pages with the current one marked, no strip on other pages.
import {fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {MainNav} from '../MainNav';
import {TournamentTabs} from '../TournamentTabs';
import {NAV_GROUPS, sectionsOf, tournamentTabs, visibleItems} from '../navGroups';

const play = NAV_GROUPS.find((group) => group.id === 'play')!;
const SIGNED_IN = {signedIn: true, kidMode: false, features: {customEvents: true}};

describe('the Play menu sections', () => {
    it('three sections in order: play now, tournaments (people, then bots), other modes', () => {
        const sections = sectionsOf(visibleItems(play, SIGNED_IN));
        expect(sections.map((section) => section.id)).toEqual(['now', 'tournaments', 'other']);
        expect(sections[1].items.map((item) => item.to)).toEqual(['/arenas', '/events', '/tournaments', '/time-machine']);
        expect(sections[2].items.map((item) => item.to)).toEqual(['/play/960', '/correspondence', '/simuls', '/masters']);
    });

    it('a group without sections is one run without a heading', () => {
        const puzzles = NAV_GROUPS.find((group) => group.id === 'puzzles')!;
        expect(sectionsOf(puzzles.items).map((section) => section.id)).toEqual([null]);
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

    it('no strip on other pages, an arena\'s own page included', () => {
        renderAt('/arenas/12');
        expect(screen.queryByTestId('tournament-tabs')).toBeNull();
    });
});
