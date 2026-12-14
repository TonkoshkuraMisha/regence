// Header menu groups (owner decision 28.11.2026): the pure rules of navGroups.ts (visible items, the active group, every
// page of the site has a place) and the MainNav behaviour - one menu at a time, switching by hover while a menu is open,
// Escape and a click outside close it, an item leads to its page (with the puzzle mode in the route state), the mobile
// panel lists every group, and every entry carries its colour glyph.

import {cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import {describe, expect, it, vi} from 'vitest';
import {MainNav} from '../MainNav';
import {isGroupActive, NAV_GROUPS, visibleItems} from '../navGroups';

function Where() {
    const location = useLocation();
    const state = location.state as { mode?: string } | null;
    return <p data-testid="where">{`${location.pathname}${state?.mode ? `#${state.mode}` : ''}`}</p>;
}

function renderNav(props = {signedIn: true, kidMode: false}, path = '/about') {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <MainNav {...props}/>
            <Routes><Route path="*" element={<Where/>}/></Routes>
        </MemoryRouter>,
    );
}

const group = (id: string) => NAV_GROUPS.find((g) => g.id === id)!;

describe('navGroups', () => {
    it('hides pages for signed-in players from a guest and feed and messages from kid mode', () => {
        const guest = visibleItems(group('community'), {signedIn: false, kidMode: false}).map((item) => item.to);
        expect(guest).not.toContain('/feed');
        const kid = visibleItems(group('community'), {signedIn: true, kidMode: true}).map((item) => item.to);
        expect(kid).not.toContain('/messages');
        expect(kid).toContain('/teams');
        const tools = visibleItems(group('tools'), {signedIn: false, kidMode: false}).map((item) => item.to);
        expect(tools).toEqual(['/tools']);
    });

    it('shows custom tournaments only while the server has them switched on (sprint 47)', () => {
        const off = visibleItems(group('play'), {signedIn: true, kidMode: false}).map((item) => item.to);
        expect(off).not.toContain('/events');
        const stillOff = visibleItems(group('play'), {signedIn: true, kidMode: false, features: {customEvents: false}});
        expect(stillOff.map((item) => item.to)).not.toContain('/events');
        const on = visibleItems(group('play'), {signedIn: false, kidMode: true, features: {customEvents: true}});
        expect(on.map((item) => item.to)).toContain('/events');       // open to guests and kids, like any tournament
        expect(isGroupActive(group('play'), '/events/7')).toBe(true);
    });

    it('marks the group of the current page: "/" only on the home page, other prefixes with their sub-pages', () => {
        expect(isGroupActive(group('play'), '/')).toBe(true);
        expect(isGroupActive(group('play'), '/puzzles')).toBe(false);
        expect(isGroupActive(group('play'), '/arenas/7')).toBe(true);
        expect(isGroupActive(group('learn'), '/learn/basics/check')).toBe(true);
        expect(isGroupActive(group('train'), '/training')).toBe(false);
    });

    it('every section page that used to be hidden inside other pages now has a menu item', () => {
        const routes = new Set(NAV_GROUPS.flatMap((g) => g.items.map((item) => item.to)));
        for (const path of ['/champions', '/arenas', '/conferences', '/time-machine', '/library', '/workout', '/programs', '/exam',
            '/repertoire', '/play/960', '/train/games', '/guess', '/watch', '/tools', '/teams', '/feed', '/messages',
            '/study', '/import', '/leaderboard', '/tournaments']) {
            expect(routes, path).toContain(path);
        }
    });
});

describe('MainNav', () => {
    it('a group with a single visible page is a link to it, with more pages a dropdown', () => {
        renderNav({signedIn: false, kidMode: false});
        const tools = screen.getByTestId('nav-group-tools');
        expect(tools.tagName).toBe('A');
        expect(tools).toHaveAttribute('href', '/tools');
        fireEvent.click(tools);
        expect(screen.getByTestId('where')).toHaveTextContent('/tools');
    });

    it('every group shows its glyph always, and the label beside it from the width where the header fits', () => {
        renderNav();
        for (const id of ['play', 'puzzles', 'learn', 'community']) {
            const button = screen.getByTestId(`nav-group-${id}`);
            const glyph = button.querySelector('svg')!;
            expect(glyph.dataset.glyph).toBe(group(id).glyph);
            expect(glyph.getAttribute('class') ?? '').not.toContain('hidden');
        }
        expect(within(screen.getByTestId('nav-group-play')).getByText('Play').className).toBe('hidden min-[1360px]:inline');
    });

    it('a group has a tooltip only where its label is hidden: no box repeating the visible word', () => {
        const wide = vi.spyOn(window, 'matchMedia').mockImplementation((query: string) => ({
            matches: query === '(min-width: 1360px)', media: query, onchange: null, addEventListener: () => undefined,
            removeEventListener: () => undefined, addListener: () => undefined, removeListener: () => undefined,
            dispatchEvent: () => false,
        }) as MediaQueryList);
        try {
            renderNav();
            expect(screen.getByTestId('nav-group-play')).not.toHaveAttribute('title');
            expect(screen.getByTestId('nav-group-play')).toHaveAttribute('aria-label', 'Play');
        } finally {
            wide.mockRestore();
        }
        cleanup();
        renderNav();
        expect(screen.getByTestId('nav-group-play')).toHaveAttribute('title', 'Play');
    });

    it('every entry of a dropdown shows its colour glyph next to the label', () => {
        renderNav();
        fireEvent.click(screen.getByTestId('nav-group-play'));
        const entries = within(screen.getByTestId('nav-panel-play')).getAllByRole('menuitem');
        expect(entries.map((entry) => entry.querySelector('svg')!.dataset.glyph))
            .toEqual(visibleItems(group('play'), {signedIn: true, kidMode: false}).map((item) => item.glyph));
        expect(screen.getByTestId('nav-group-play').querySelector('svg')!.dataset.glyph).toBe('knight');
    });

    it('opens one menu at a time, switches by hover while open, closes on Escape and a click outside', () => {
        renderNav();
        fireEvent.click(screen.getByTestId('nav-group-play'));
        expect(screen.getByTestId('nav-panel-play')).toBeInTheDocument();
        expect(screen.getByTestId('nav-group-play')).toHaveAttribute('aria-expanded', 'true');

        fireEvent.mouseEnter(screen.getByTestId('nav-group-train').parentElement!);
        expect(screen.queryByTestId('nav-panel-play')).not.toBeInTheDocument();
        expect(screen.getByTestId('nav-panel-train')).toBeInTheDocument();

        fireEvent.keyDown(document, {key: 'Escape'});
        expect(screen.queryByTestId('nav-panel-train')).not.toBeInTheDocument();
        // With every menu closed, hovering opens nothing: a menu opens by a click.
        fireEvent.mouseEnter(screen.getByTestId('nav-group-watch').parentElement!);
        expect(screen.queryByTestId('nav-panel-watch')).not.toBeInTheDocument();

        fireEvent.click(screen.getByTestId('nav-group-watch'));
        fireEvent.mouseDown(document.body);
        expect(screen.queryByTestId('nav-panel-watch')).not.toBeInTheDocument();
    });

    it('an item leads to its page, with the puzzle mode in the route state, and the menu closes', () => {
        renderNav();
        fireEvent.click(screen.getByTestId('nav-group-puzzles'));
        fireEvent.click(within(screen.getByTestId('nav-panel-puzzles')).getByRole('menuitem', {name: 'Puzzle of the day'}));
        expect(screen.getByTestId('where')).toHaveTextContent('/puzzles#daily');
        expect(screen.queryByTestId('nav-panel-puzzles')).not.toBeInTheDocument();

        fireEvent.click(screen.getByTestId('nav-group-train'));
        fireEvent.click(screen.getByRole('menuitem', {name: 'Diagnostic exam'}));
        expect(screen.getByTestId('where')).toHaveTextContent('/exam');
    });

    it('the group of the current page is highlighted', () => {
        renderNav(undefined, '/learn/mates');
        const highlighted = (id: string) => screen.getByTestId(`nav-group-${id}`).className.split(' ').includes('text-amber-300');
        expect(highlighted('learn')).toBe(true);
        expect(highlighted('play')).toBe(false);
    });

    it('the mobile button opens a panel with every group and closes it after a choice', () => {
        renderNav({signedIn: false, kidMode: false});
        fireEvent.click(screen.getByTestId('nav-mobile-toggle'));
        const panel = screen.getByTestId('nav-mobile-panel');
        for (const name of ['Play', 'Puzzles', 'School', 'Trainers', 'Watch', 'Community', 'Tools']) {
            expect(within(panel).getByRole('region', {name})).toBeInTheDocument();
        }
        // A guest sees no pages that need an account.
        expect(within(panel).queryByRole('link', {name: 'Messages'})).not.toBeInTheDocument();
        fireEvent.click(within(panel).getByRole('link', {name: 'Game library'}));
        expect(screen.getByTestId('where')).toHaveTextContent('/library');
        expect(screen.queryByTestId('nav-mobile-panel')).not.toBeInTheDocument();
    });
});
