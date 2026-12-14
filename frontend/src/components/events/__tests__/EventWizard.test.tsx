// The tournament wizard (task 47.5b): a preset, the steps, the review in plain words and the request it publishes; a
// child in kid mode gets no text fields (the server names the tournament).
import {fireEvent, render, screen, waitFor} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setToken} from '../../../services/authToken';
import {setKidModeOn} from '../../../services/kidMode';
import {EventWizard} from '../EventWizard';

function serve(refusal?: { code: string; params: Record<string, number> }) {
    const posts: unknown[] = [];
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
        const path = String(url);
        if (init.method === 'POST') {
            posts.push(JSON.parse(String(init.body)));
            if (refusal) {
                return {ok: false, status: 400, json: async () => ({detail: {...refusal, message: refusal.code}})} as Response;
            }
        }
        const body = path.includes('/clubs') ? {coached: [], joined: [], max_clubs: 5}
            : path.includes('/teams') ? {team: null} : {id: 12};
        return {ok: true, status: 200, json: async () => body} as Response;
    }));
    return posts;
}

function open() {
    render(
        <MemoryRouter initialEntries={['/events/new']}>
            <Routes>
                <Route path="/events/new" element={<EventWizard/>}/>
                <Route path="/events/:eventId" element={<p data-testid="landed">landed</p>}/>
            </Routes>
        </MemoryRouter>,
    );
}

beforeEach(() => setToken('jwt'));
afterEach(() => {
    setToken(null);
    setKidModeOn(false);
    vi.unstubAllGlobals();
});

describe('the tournament wizard', () => {
    it('a preset, the steps and the published request', async () => {
        const posts = serve();
        open();
        fireEvent.click(screen.getByTestId('preset-clubFriday'));
        fireEvent.change(screen.getByTestId('wizard-title'), {target: {value: 'Club Friday'}});
        for (let step = 0; step < 4; step += 1) fireEvent.click(screen.getByTestId('wizard-next'));
        expect(screen.getByTestId('wizard-review')).toHaveTextContent('Swiss, 5 rounds, 3+2 (Blitz), up to 32 players');
        fireEvent.click(screen.getByTestId('wizard-publish'));
        expect(await screen.findByTestId('landed')).toBeInTheDocument();
        expect(posts[0]).toMatchObject({format: 'swiss', title: 'Club Friday', rounds: 5, base_time_ms: 180000,
            increment_ms: 2000, checkin_minutes: 10, audience: 'open'});
    });

    it('the organiser moves a tie-break up and the request carries the order (task 47.3)', async () => {
        const posts = serve();
        open();
        fireEvent.click(screen.getByTestId('preset-clubFriday'));
        fireEvent.change(screen.getByTestId('wizard-title'), {target: {value: 'Club Friday'}});
        for (let step = 0; step < 2; step += 1) fireEvent.click(screen.getByTestId('wizard-next'));
        expect(screen.getByTestId('wizard-tiebreaks')).toHaveTextContent('Buchholz cut 1');
        fireEvent.click(screen.getByTestId('tiebreak-up-sonneborn_berger'));
        fireEvent.click(screen.getByTestId('tiebreak-up-sonneborn_berger'));
        expect(screen.queryByTestId('tiebreak-up-sonneborn_berger')).toBeNull();    // first now: nothing above it
        for (let step = 0; step < 2; step += 1) fireEvent.click(screen.getByTestId('wizard-next'));
        fireEvent.click(screen.getByTestId('wizard-publish'));
        expect(await screen.findByTestId('landed')).toBeInTheDocument();
        expect((posts[0] as {tiebreaks: string[]}).tiebreaks).toEqual(['sonneborn_berger', 'buchholz_cut1', 'buchholz', 'wins', 'direct_encounter']);
    });

    it('a club audience is offered only to a coach', async () => {
        serve();
        open();
        for (let step = 0; step < 1; step += 1) fireEvent.click(screen.getByTestId('wizard-next'));
        await waitFor(() => expect(screen.getByTestId('audience-club')).toBeDisabled());
    });

    it('its controls wear the site palette, and an option that cannot be taken looks so (owner, 13.12)', async () => {
        serve();
        open();
        fireEvent.click(screen.getByTestId('wizard-next'));
        await waitFor(() => expect(screen.getByTestId('audience-club')).toBeDisabled());
        for (const audience of ['open', 'club', 'team', 'invited', 'code']) {
            expect(screen.getByTestId(`audience-${audience}`)).toHaveClass('accent-amber-600', 'scheme-dark');
        }
        expect(screen.getByTestId('audience-club').closest('label')).toHaveClass('opacity-50');
        expect(screen.getByTestId('audience-open').closest('label')).not.toHaveClass('opacity-50');
        // A field wears the site's shared field style; the dark scheme of native controls is set once for the whole page
        // (index.css, :root - visual pass step 2), checked in config/__tests__/formControls.test.ts.
        expect(screen.getByTestId('wizard-max')).toHaveClass('field');
    });

    it('a child gets no text fields', () => {
        serve();
        setKidModeOn(true);
        open();
        expect(screen.getByTestId('wizard-kid-note')).toBeInTheDocument();
        expect(screen.queryByTestId('wizard-title')).toBeNull();
    });
});


describe('the wizard after its review', () => {
    it('a refusal leads back to its step with the message on top', async () => {
        serve({code: 'event_rounds_invalid', params: {min: 3, max: 15}});
        open();
        fireEvent.change(screen.getByTestId('wizard-title'), {target: {value: 'Cup'}});
        for (let step = 0; step < 4; step += 1) fireEvent.click(screen.getByTestId('wizard-next'));
        fireEvent.click(screen.getByTestId('wizard-publish'));
        expect(await screen.findByTestId('wizard-error')).toBeInTheDocument();
        expect(screen.getByTestId('wizard-rounds')).toBeInTheDocument();          // the format step is open
    });

    it('a cleared start keeps Publish off', () => {
        const posts = serve();
        open();
        fireEvent.change(screen.getByTestId('wizard-start'), {target: {value: ''}});
        for (let step = 0; step < 4; step += 1) fireEvent.click(screen.getByTestId('wizard-next'));
        expect(screen.getByTestId('wizard-bad-start')).toBeInTheDocument();
        expect(screen.getByTestId('wizard-publish')).toBeDisabled();
        fireEvent.click(screen.getByTestId('wizard-publish'));
        expect(posts).toEqual([]);
    });
});
