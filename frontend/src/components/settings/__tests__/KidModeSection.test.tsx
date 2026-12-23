// Kid mode in the settings, a forgotten guardian code (task 41.11): the "Forgot the code?" button shows only while the code
// is needed; with a bound address the letter goes there without asking; without one nothing can be sent (task 39.21) and
// the section asks the guardian to link their address with the code. The account's name for the password manager sits
// next to the account password only (task 41.21).

import {fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {KidModeSection} from '../KidModeSection';

const response = (status: number, body: unknown = {}) => ({ok: status < 400, status, json: async () => body}) as Response;

function renderSection(props: { enabled: boolean; guardianCodeSet: boolean; emailBound: boolean }) {
    return render(<KidModeSection sectionClass="" headingClass="" inputClass="" onChange={() => undefined} username="alice"
                                  {...props}/>);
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

    it('without a bound address nothing can be sent, and the guardian is asked to link theirs', () => {
        const fetchMock = vi.fn(async () => response(202));
        vi.stubGlobal('fetch', fetchMock);
        renderSection({enabled: true, guardianCodeSet: true, emailBound: false});
        expect(screen.getByTestId('settings-kid-link-email')).toHaveTextContent('Link the guardian’s e-mail with this code');
        fireEvent.click(screen.getByTestId('settings-kid-forgot'));
        expect(screen.getByTestId('settings-kid-forgot-note')).toHaveTextContent('contact the site’s support');
        expect(screen.queryByTestId('settings-kid-forgot-send')).toBeNull();
        expect(screen.queryByRole('textbox')).toBeNull();
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('with a bound address there is no prompt to link one', () => {
        renderSection({enabled: true, guardianCodeSet: true, emailBound: true});
        expect(screen.queryByTestId('settings-kid-link-email')).toBeNull();
    });
});

describe('KidModeSection: the optional guardian code', () => {
    it('has a short placeholder; the rule it sets is a visible line under the field (visual pass, step 15)', () => {
        renderSection({enabled: false, guardianCodeSet: false, emailBound: true});

        expect(screen.getByTestId('settings-kid-code')).toHaveAttribute('placeholder', 'Guardian code (optional)');
        expect(screen.getByTestId('settings-kid-code-hint')).toHaveTextContent('If you set a code, only it turns the mode off.');
    });
});

describe('kid mode and the password manager (task 41.21)', () => {
    it('the account password has the account name before it; a form asking only for the guardian code has none', () => {
        const {unmount} = renderSection({enabled: false, guardianCodeSet: false, emailBound: true});
        const name = screen.getByTestId('account-name-field') as HTMLInputElement;
        expect(name).toHaveAttribute('autocomplete', 'username');
        expect(name.value).toBe('alice');
        expect(name.compareDocumentPosition(screen.getByTestId('settings-kid-password')) & Node.DOCUMENT_POSITION_FOLLOWING)
            .toBeTruthy();
        unmount();

        // Turning the mode off with the guardian code: no account password, so nothing here looks like a sign-in form.
        renderSection({enabled: true, guardianCodeSet: true, emailBound: true});
        expect(screen.getByTestId('settings-kid-code')).toBeInTheDocument();
        expect(screen.queryByTestId('account-name-field')).toBeNull();
    });
});
