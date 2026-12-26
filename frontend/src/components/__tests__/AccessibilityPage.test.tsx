// The accessibility statement (task 49.6): what works, what does not yet, how to report a barrier, the review date and the
// links back; every text exists in both catalogues (the catalogue parity test checks the key sets match).

import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {AccessibilityPage} from '../AccessibilityPage';
import {en} from '../../i18n/messages/en';
import {uk} from '../../i18n/messages/uk';

const WORKS = ['keyboard', 'screenReader', 'blindfold', 'contrast', 'colour', 'motion', 'languages'];
const GAPS = ['charts', 'otherBoards', 'secondaryText', 'verdict', 'pointer'];

describe('accessibility page', () => {
    it('lists what works and what does not yet, how to report, the review date and the links back', () => {
        render(<MemoryRouter><AccessibilityPage/></MemoryRouter>);
        const page = screen.getByTestId('accessibility-page');
        for (const key of [...WORKS, ...GAPS]) expect(screen.getByTestId(`accessibility-${key}`)).toBeInTheDocument();
        expect(page.querySelectorAll('li')).toHaveLength(WORKS.length + GAPS.length);
        expect(page.textContent).toContain('WCAG 2.2 level AA');
        expect(page.textContent).toContain('Report a problem');
        expect(screen.getByTestId('accessibility-reviewed')).toHaveTextContent('26 December 2026');
        expect(page.textContent).not.toMatch(/accessibility\.\w/);   // no raw key leaks through
        expect(screen.getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['/help', '/about']);
    });

    it('names the controls by the labels the site shows', () => {
        // The statement quotes interface labels: keep it in step with them.
        expect(en.accessibility.works.screenReaderBody).toContain(`“${en.a11y.describe}”`);
        expect(uk.accessibility.works.screenReaderBody).toContain(`«${uk.a11y.describe}»`);
        expect(en.accessibility.works.blindfoldBody).toContain(`“${en.blindfold.levels.full}”`);
        expect(uk.accessibility.works.blindfoldBody).toContain(`«${uk.blindfold.levels.full}»`);
        expect(en.accessibility.works.blindfoldBody).toContain(`“${en.blindfold.levels.own}”`);
        expect(uk.accessibility.works.blindfoldBody).toContain(`«${uk.blindfold.levels.own}»`);
        // The peek button reads "Peek (3 s)": the statement quotes its word without the time.
        const peekWord = (label: string) => label.replace(/\s*\(.*\)$/, '');
        expect(en.accessibility.works.blindfoldBody).toContain(`“${peekWord(en.blindfold.peek)}”`);
        expect(uk.accessibility.works.blindfoldBody).toContain(`«${peekWord(uk.blindfold.peek)}»`);
        expect(en.accessibility.reportBody).toContain(`“${en.nav.reportProblem}”`);
        expect(uk.accessibility.reportBody).toContain(`«${uk.nav.reportProblem}»`);
        expect(en.accessibility.works.contrastBody).toContain(`“${en.settings.siteSkins.contrast}”`);
        expect(uk.accessibility.works.contrastBody).toContain(`«${uk.settings.siteSkins.contrast}»`);
    });
});
