// Kid mode in the settings, a forgotten guardian code (task 41.11): the "Forgot the code?" button shows only while the code
// is needed; with a bound address the letter goes there without asking, without one the guardian types theirs.

import {fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {KidModeSection} from '../KidModeSection';

const response = (status: number, body: unknown = {}) => ({ok: status < 400, status, json: async () => body}) as Response;

function renderSection(props: { enabled: boolean; guardianCodeSet: boolean; emailBound: boolean }) {
    return render(<KidModeSection sectionClass="" headingClass="" inputClass="" onChange={() => undefined} {...props}/>);
}

afterEach(() => vi.unstubAllGlobals());

describe('KidModeSection: a forgotten guardian code', () => {
    it('is offered only while kid mode is on with a guardian code', () => {
        renderSection({enabled: true, guardianCodeSet: false, emailBound: true});
        expect(screen.queryByTestId('settings-kid-forgot')).toBeNull();
    });

    it('with a bound address the letter goes there without asking for one', async () => {
        const fetchMock = vi.fn(async () => response(202, {email: 'pa***@example.org'}));
        vi.stubGlobal('fetch', fetchMock);
        renderSection({enabled: true, guardianCodeSet: true, emailBound: true});
        fireEvent.click(screen.getByTestId('settings-kid-forgot'));
        expect(screen.queryByTestId('settings-kid-forgot-email')).toBeNull();
        fireEvent.click(screen.getByTestId('settings-kid-forgot-send'));
        expect(await screen.findByRole('status')).toHaveTextContent('The letter went to pa***@example.org');
        const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
        expect(url).toContain('/account/guardian-code/forgot');
        expect(JSON.parse(String(init.body))).toEqual({});
    });

    it('without an address the guardian types one; a refusal shows the server text', async () => {
        const fetchMock = vi.fn(async () => response(409, {detail: {code: 'email_taken'}}));
        vi.stubGlobal('fetch', fetchMock);
        renderSection({enabled: true, guardianCodeSet: true, emailBound: false});
        fireEvent.click(screen.getByTestId('settings-kid-forgot'));
        const send = screen.getByTestId('settings-kid-forgot-send');
        expect(send).toBeDisabled();
        fireEvent.change(screen.getByTestId('settings-kid-forgot-email'), {target: {value: ' parent@example.org '}});
        fireEvent.click(send);
        expect(await screen.findByRole('alert')).toBeInTheDocument();
        expect(JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body)))
            .toEqual({email: 'parent@example.org'});
    });
});
