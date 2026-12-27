// "Who runs regence" (task 49.1, owner decision of 27.12.2026): the terms, the privacy summary and the help page end with the
// operator - a private individual in Ukraine, without a name or a street address - and the one contact address as a mail link.
import {render, screen, within} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {CONTACT_EMAIL} from '../../config/operator';
import {HelpPage} from '../HelpPage';
import {PrivacyPage} from '../PrivacyPage';
import {TermsPage} from '../TermsPage';

describe('OperatorNotice', () => {
    it.each([
        ['terms', <TermsPage key="terms"/>],
        ['privacy', <PrivacyPage key="privacy"/>],
        ['help', <HelpPage key="help"/>],
    ])('the %s page names the operator and links the contact address', (_name, page) => {
        render(<MemoryRouter>{page}</MemoryRouter>);
        const notice = screen.getByTestId('operator-notice');
        expect(within(notice).getByRole('heading', {level: 2})).toHaveTextContent('Who runs regence');
        expect(notice).toHaveTextContent('private individual in Ukraine');
        const link = within(notice).getByRole('link', {name: CONTACT_EMAIL});
        expect(link).toHaveAttribute('href', `mailto:${CONTACT_EMAIL}`);
        expect(CONTACT_EMAIL).toBe('support@regence.club');
    });
});
