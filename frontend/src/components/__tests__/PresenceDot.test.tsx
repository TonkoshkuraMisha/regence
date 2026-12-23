// The player status dot (PresenceDot.tsx, task 44.1): each status has its look and accessible label, a playing player's
// labelled dot opens the live game to watch, a hidden or unknown status draws nothing, and PlayerAvatar puts the dot on
// its corner only when asked.

import {render, screen} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useLocation} from 'react-router-dom';
import userEvent from '@testing-library/user-event';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {Presence} from '../../services/presence';

const statuses = new Map<string, Presence | null>();
const asked: (string | null | undefined)[] = [];
vi.mock('../../services/presence', () => ({
    usePresence: (name: string | null | undefined) => {
        asked.push(name);
        return name ? statuses.get(name) ?? null : null;
    },
}));

const {NameWithStatus, PresenceDot} = await import('../PresenceDot');
const {PlayerAvatar} = await import('../PlayerAvatar');

function SpectateTarget() {
    const location = useLocation();
    return <div data-testid="board">{JSON.stringify(location.state)}</div>;
}

const renderAt = (ui: React.ReactNode) => render(
    <MemoryRouter initialEntries={['/arena/1']}>
        <Routes>
            <Route path="/arena/1" element={ui}/>
            <Route path="/" element={<SpectateTarget/>}/>
        </Routes>
    </MemoryRouter>,
);

afterEach(() => statuses.clear());

describe('PresenceDot', () => {
    it.each([
        ['online', 'online'], ['playing', 'playing'], ['offline', 'offline'],
    ] as const)('%s shows its label', (status, label) => {
        statuses.set('anna', {status, game_id: null});
        renderAt(<PresenceDot username="anna"/>);
        expect(screen.getByTestId('presence-dot')).toHaveAttribute('data-status', status);
        expect(screen.getByText(label)).toBeInTheDocument();
    });

    it('a hidden or unknown status draws nothing', () => {
        statuses.set('kid', null);
        renderAt(<><PresenceDot username="kid"/><PresenceDot username="never-asked" shape="badge"/></>);
        expect(screen.queryByTestId('presence-dot')).not.toBeInTheDocument();
    });

    it('a playing player\'s labelled dot opens the live game to watch', async () => {
        statuses.set('anna', {status: 'playing', game_id: 42});
        renderAt(<PresenceDot username="anna"/>);
        await userEvent.click(screen.getByTitle('Watch the game'));
        expect(screen.getByTestId('board')).toHaveTextContent('{"spectate":42}');
    });

    it('the labelled dot is one line: the dot and the word in a row that never wraps (owner request 23.12.2026)', () => {
        statuses.set('anna', {status: 'offline', game_id: null});
        renderAt(<PresenceDot username="anna"/>);
        const dot = screen.getByTestId('presence-dot');
        expect(dot).toHaveClass('flex-row', 'whitespace-nowrap');
        expect(dot).not.toHaveClass('flex-col');
    });

    it('the badge and the bare dot carry the label as their accessible name', () => {
        statuses.set('anna', {status: 'online', game_id: null});
        statuses.set('boris', {status: 'offline', game_id: null});
        renderAt(<><PresenceDot username="anna" shape="badge"/><PresenceDot username="boris" shape="dot"/></>);
        expect(screen.getByRole('img', {name: 'online'})).toBeInTheDocument();
        expect(screen.getByRole('img', {name: 'offline'})).toBeInTheDocument();
    });

    it('PlayerAvatar shows the dot only with presence', () => {
        statuses.set('anna', {status: 'online', game_id: null});
        const {rerender} = renderAt(<PlayerAvatar username="anna"/>);
        expect(screen.queryByTestId('presence-dot')).not.toBeInTheDocument();
        rerender(
            <MemoryRouter><PlayerAvatar username="anna" presence/></MemoryRouter>,
        );
        expect(screen.getByTestId('presence-dot')).toHaveAttribute('data-status', 'online');
    });
});


describe('PresenceDot: names that have no status (task 44.1, step 2)', () => {
    it('a hidden child and an erased account are never asked about, so a place can pass every name it shows', () => {
        statuses.set('?', {status: 'online', game_id: null});
        statuses.set('deleted_7', {status: 'online', game_id: null});
        asked.length = 0;
        renderAt(<>
            <PresenceDot username="?" shape="dot"/>
            <PresenceDot username="deleted_7" shape="dot"/>
            <PresenceDot username={null} shape="dot"/>
        </>);
        expect(screen.queryByTestId('presence-dot')).toBeNull();
        expect(asked.every((name) => name === null || name === undefined)).toBe(true);
        expect(asked.length).toBeGreaterThan(0);
    });
});

describe('NameWithStatus (task 44.1, step 2)', () => {
    it('the dot and the name are one inline box, so a line never breaks between them; after puts the dot last', () => {
        statuses.set('anna', {status: 'online', game_id: null});
        renderAt(<p>
            <NameWithStatus username="anna">anna</NameWithStatus>
            <NameWithStatus username="anna" after>anna-after</NameWithStatus>
            <NameWithStatus username={null}>nobody</NameWithStatus>
        </p>);
        const box = screen.getByText('anna');
        expect(box).toHaveClass('inline-flex');
        expect(box.firstElementChild).toHaveAttribute('data-testid', 'presence-dot');
        expect(screen.getByText('anna-after').lastElementChild).toHaveAttribute('data-testid', 'presence-dot');
        // Without a status the name stands alone.
        expect(screen.getByText('nobody').children).toHaveLength(0);
    });
});
