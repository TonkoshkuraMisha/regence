// The opponent's favourite openings (task 21.2): a table search, adding up to three, removal, names of the chosen ones by positions;
// a Ukrainian reader sees the names translated (task 54.4).

import {act, fireEvent, render, screen} from '@testing-library/react';
import {useState} from 'react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {FavoriteOpeningsPicker, OpeningsLine} from '../FavoriteOpeningsPicker';
import {loadCatalog, setLanguage} from '../../../i18n';

const RUY = {eco: 'C60', name: 'Ruy Lopez', epd: 'ruy', moves: ['e2e4', 'e7e5', 'g1f3', 'b8c6', 'f1b5']};
const ITALIAN = {eco: 'C50', name: 'Italian Game', epd: 'ita', moves: ['e2e4', 'e7e5', 'g1f3', 'b8c6', 'f1c4']};
const SICILIAN = {eco: 'B20', name: 'Sicilian Defense', epd: 'sic', moves: ['e2e4', 'c7c5']};
const ALL = [RUY, ITALIAN, SICILIAN, {eco: 'D06', name: "Queen's Gambit", epd: 'qg', moves: ['d2d4', 'd7d5', 'c2c4']}];

function stub() {
    const mock = vi.fn(async (url: string) => {
        const params = new URL(String(url), 'http://x').searchParams;
        const epds = params.getAll('epd');
        const q = (params.get('q') ?? '').toLowerCase();
        const found = epds.length ? ALL.filter((o) => epds.includes(o.epd)) : ALL.filter((o) => o.name.toLowerCase().includes(q) || q === 'all');
        return {ok: true, json: async () => ({openings: found})} as Response;
    });
    vi.stubGlobal('fetch', mock);
    return mock;
}

function Harness() {
    const [value, setValue] = useState({white: [] as string[], black: ['sic']});
    return (
        <>
            <FavoriteOpeningsPicker white={value.white} black={value.black} onChange={(side, epds) => setValue((v) => ({...v, [side]: epds}))}/>
            <OpeningsLine white={value.white} black={value.black}/>
        </>
    );
}

const search = async (side: 'white' | 'black', text: string) => {
    fireEvent.change(screen.getByTestId(`openings-search-${side}`), {target: {value: text}});
    await act(async () => {
        vi.advanceTimersByTime(300);
    });
};

afterEach(() => {
    setLanguage('en', {persist: false});
    vi.unstubAllGlobals();
    vi.useRealTimers();
});

describe('favourite openings', () => {
    it('the chosen ones are shown by names; the search adds, up to three; removal', async () => {
        vi.useFakeTimers();
        stub();
        await act(async () => render(<Harness/>));
        expect(screen.getByTestId('openings-black')).toHaveTextContent('B20 Sicilian Defense');
        expect(screen.getByTestId('openings-line')).toHaveTextContent('♚ Sicilian Defense');

        await search('white', 'ruy');
        await act(async () => fireEvent.click(screen.getAllByTestId('opening-option-white')[0]));
        expect(screen.getByTestId('openings-white')).toHaveTextContent('C60 Ruy Lopez');
        expect(screen.getByTestId('openings-line')).toHaveTextContent('♔ Ruy Lopez · ♚ Sicilian Defense');

        await search('white', 'all');
        const options = screen.getAllByTestId('opening-option-white');
        expect(options[0]).toBeDisabled();  // already chosen
        await act(async () => fireEvent.click(options[1]));
        await search('white', 'all');
        await act(async () => fireEvent.click(screen.getAllByTestId('opening-option-white')[3]));
        expect(screen.queryByTestId('openings-search-white')).toBeNull();  // three — no more allowed

        await act(async () => fireEvent.click(screen.getByLabelText('Remove Ruy Lopez')));
        expect(screen.getByTestId('openings-white')).not.toHaveTextContent('Ruy Lopez');
        expect(screen.getByTestId('openings-search-white')).toBeInTheDocument();
    });

    it('a short query does not search; without openings there is no card line', async () => {
        vi.useFakeTimers();
        const mock = stub();
        const {container} = await act(async () => render(<OpeningsLine/>));
        expect(container).toBeEmptyDOMElement();
        await act(async () => render(<FavoriteOpeningsPicker white={[]} black={[]} onChange={() => undefined}/>));
        await search('white', 'r');
        expect(mock).not.toHaveBeenCalled();
    });
});

describe('a failed opening search (task 48.12)', () => {
    it('says the search failed instead of showing no openings, and "Try again" searches again', async () => {
        vi.useFakeTimers();
        let down = true;
        const mock = stub();
        const ok = mock.getMockImplementation()!;
        mock.mockImplementation(async (url: string) => (down && String(url).includes('q=')
            ? {ok: false, status: 503, json: async () => ({})} as Response
            : ok(url)));
        render(<Harness/>);
        await search('white', 'ruy');
        expect(screen.getByTestId('openings-search-failed-white')).toBeInTheDocument();
        down = false;
        fireEvent.click(screen.getByTestId('openings-search-failed-white-retry'));
        await act(async () => {
            vi.advanceTimersByTime(300);
        });
        expect(screen.queryByTestId('openings-search-failed-white')).toBeNull();
        expect(screen.getByText(/Ruy Lopez/)).toBeInTheDocument();
    });
    it('a broken search answer is the search failure, not a crash (task 48.16)', async () => {
        vi.useFakeTimers();
        const mock = stub();
        const ok = mock.getMockImplementation()!;
        mock.mockImplementation(async (url: string) => (String(url).includes('q=')
            ? {ok: true, status: 200, json: async () => ({openings: [{name: 'Ruy Lopez'}]})} as Response
            : ok(url)));
        render(<Harness/>);
        await search('white', 'ruy');
        expect(screen.getByTestId('openings-search-failed-white')).toBeInTheDocument();
    });

    it('shows the chosen ones and the card line in Ukrainian to a Ukrainian reader', async () => {
        stub();
        await loadCatalog('uk');
        setLanguage('uk', {persist: false});
        render(<Harness/>);
        expect(await screen.findByText('B20 Сицилійський захист')).toBeInTheDocument();
        expect(screen.getByTestId('openings-line')).toHaveTextContent('♚ Сицилійський захист');
    });
});
