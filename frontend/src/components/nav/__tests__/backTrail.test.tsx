// --- FILE: frontend/src/components/nav/__tests__/backTrail.test.tsx ---
// The way back (owner rule of 13.12.2026: no page is a dead end): where the back link of a page leads, the bar under the
// header, a page's own target - and a guard that every route of App.tsx has a way back unless it is a menu page or a
// board screen.

import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {render, screen} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {backTarget} from '../backTrail';
import {BackBar, BackProvider, useBackOverride} from '../BackBar';
import {NAV_GROUPS} from '../navGroups';

describe('backTarget', () => {
    it('a menu page needs no back link; a nested page goes to its nearest menu page', () => {
        expect(backTarget('/')).toBeNull();
        expect(backTarget('/arenas')).toBeNull();
        expect(backTarget('/events/12')).toEqual({to: '/events', label: 'nav.items.events'});
        expect(backTarget('/arenas/1009')).toEqual({to: '/arenas', label: 'nav.items.arenas'});
        expect(backTarget('/learn/mates/back-rank')).toEqual({to: '/learn/mates', label: 'nav.items.mates'});
        expect(backTarget('/train/games/room/AB12')).toEqual({to: '/train/games', label: 'nav.items.coachGames'});
        expect(backTarget('/clubs/7/')).toEqual({to: '/clubs', label: 'nav.items.clubs'});
    });

    it('a profile goes to the leaderboard; a one-level page outside the menu goes home', () => {
        expect(backTarget('/profile/alice')).toEqual({to: '/leaderboard', label: 'nav.items.leaderboard'});
        expect(backTarget('/settings')).toEqual({to: '/', label: 'nav.back.home'});
        expect(backTarget('/rules')).toEqual({to: '/', label: 'nav.back.home'});
    });
});

/** Board screens keep their height for the board (App.tsx, isSingleScreenRoute): they show no bar. */
const BOARD_SCREENS = [/^\/$/, /^\/challenge\//, /^\/(game|library\/game|import\/game)\//];

describe('every page has a way back (guard)', () => {
    it('each route of App.tsx is a menu page, a board screen or has a back link', () => {
        const app = readFileSync(resolve(__dirname, '../../../App.tsx'), 'utf8');
        const routes = [...app.matchAll(/<Route path="([^"*]+)"/g)].map((m) => m[1].replace(/:[A-Za-z]+/g, 'x1'));
        expect(routes.length).toBeGreaterThan(50);
        const menu = new Set(NAV_GROUPS.flatMap((g) => g.items.map((i) => i.to)));
        const dead = routes.filter((path) => !menu.has(path) && !BOARD_SCREENS.some((re) => re.test(path))
            && backTarget(path) === null);
        expect(dead).toEqual([]);
    });
});

function Arena({eventId}: { eventId: number | null }) {
    useBackOverride(eventId ? {to: `/events/${eventId}`, label: 'events.backToEvent'} : null);
    return <p>arena</p>;
}

function shell(path: string, page: React.ReactNode) {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <BackProvider>
                <BackBar/>
                <Routes>
                    <Route path="*" element={page}/>
                </Routes>
            </BackProvider>
        </MemoryRouter>,
    );
}

describe('BackBar', () => {
    it('shows "← <parent page>" on a nested page and nothing on a menu page', () => {
        shell('/events/12', <p>event</p>);
        expect(screen.getByTestId('back-link')).toHaveAttribute('href', '/events');
        expect(screen.getByTestId('back-link')).toHaveTextContent('Tournaments by players');
    });

    it('is absent on a menu page', () => {
        shell('/arenas', <p>arenas</p>);
        expect(screen.queryByTestId('back-bar')).toBeNull();
    });

    it('a page may name a closer place: an arena of a player tournament goes back to the tournament', () => {
        shell('/arenas/9', <Arena eventId={12}/>);
        expect(screen.getByTestId('back-link')).toHaveAttribute('href', '/events/12');
        expect(screen.getByTestId('back-link')).toHaveTextContent('Tournament page');
    });

    it('a site arena keeps the address rule', () => {
        shell('/arenas/9', <Arena eventId={null}/>);
        expect(screen.getByTestId('back-link')).toHaveAttribute('href', '/arenas');
    });
});
