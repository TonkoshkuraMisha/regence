// The help page (task 49.9): every question with its answer and the links to the rules (the Ukrainian text is the same
// keys - the catalogue parity test checks both have them).

import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {HelpPage} from '../HelpPage';
import {uk} from '../../i18n/messages/uk';

describe('help page', () => {
    it('shows the eight questions and the rule links', () => {
        render(<MemoryRouter><HelpPage/></MemoryRouter>);
        const page = screen.getByTestId('help-page');
        expect(page.querySelectorAll('section')).toHaveLength(9); // eight answers and who runs the site (task 49.1)
        expect(screen.getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['mailto:support@regence.club', '/rules', '/terms', '/privacy', '/accessibility']);
        expect(page.textContent).toContain('Forgot your password?');
        expect(page.textContent).not.toMatch(/help\.q\d/);
    });

    it('has every answer in Ukrainian too', () => {
        for (let n = 1; n <= 8; n += 1) {
            expect((uk.help as Record<string, string>)[`q${n}Body`]).toBeTruthy();
        }
    });
});
