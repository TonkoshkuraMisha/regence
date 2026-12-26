// The X-ray layer of the board is a chunk of its own (task 48.10, xray/lazyXrayOverlay.ts): the board fetches it as soon
// as a mode is on and draws it once it arrives; with no mode on nothing is fetched and there is no layer.
import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import Chessboard from '../Chessboard';
import {mockFetchRouter} from '../../test/mocks';
import {resetBotCatalogCache} from '../../services/botCatalog';
import {setToken} from '../../services/authToken';

const preloadXrayOverlay = vi.fn();
vi.mock('../xray/lazyXrayOverlay', async (importOriginal) => {
    const actual = await importOriginal<typeof import('../xray/lazyXrayOverlay')>();
    return {...actual, preloadXrayOverlay: () => preloadXrayOverlay()};
});
vi.mock('../../services/gameSocket', () => ({
    gameSocket: {
        connect: vi.fn(), setBoard: vi.fn(), setLiveGame: vi.fn(), disconnect: vi.fn(), isOnline: vi.fn(() => true),
        send: vi.fn(), on: vi.fn(), off: vi.fn(),
    },
}));
vi.mock('../../services/soundEngine', async (importOriginal) => {
    const actual = await importOriginal<typeof import('../../services/soundEngine')>();
    return {...actual, soundEngine: {play: vi.fn(), isMuted: vi.fn(() => false), toggleMute: vi.fn(() => true)}};
});

function renderBoard() {
    vi.stubGlobal('fetch', mockFetchRouter({
        '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
        '/profile/matchmaking/queue': () => [],
        '/profile/games/live': () => [],
        '/profile/games/my-active': () => ({active: false}),
    }));
    return render(<MemoryRouter initialEntries={['/']}><Chessboard/></MemoryRouter>);
}

beforeEach(() => {
    preloadXrayOverlay.mockClear();
    resetBotCatalogCache();
    setToken('test-token');
});
afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('the X-ray layer is a chunk of its own (task 48.10)', () => {
    it('a mode saved on: the chunk is fetched with the board and the layer is drawn once it arrives', async () => {
        localStorage.setItem('regence_xray_modes', JSON.stringify(['control']));
        renderBoard();
        expect(preloadXrayOverlay).toHaveBeenCalledTimes(1);
        expect(await screen.findByTestId('xray-overlay')).toBeInTheDocument();
    });

    it('no mode on: nothing is fetched and there is no layer', async () => {
        renderBoard();
        await screen.findByRole('group', {name: /board/i});
        expect(preloadXrayOverlay).not.toHaveBeenCalled();
        expect(screen.queryByTestId('xray-overlay')).toBeNull();
    });
});
