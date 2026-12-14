// The site colours section of the settings (owner decision 14.12.2026): both skins are offered with a preview painted by
// the skin itself, the saved one is pressed, and a click repaints the page at once and is remembered.
import {fireEvent, render, screen} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it} from 'vitest';
import {getSavedSiteSkin} from '../../../config/siteSkin';
import {SiteSkinSection} from '../SiteSkinSection';

const renderSection = () => render(<SiteSkinSection sectionClass="" headingClass="" optionClass={() => ''}/>);

beforeEach(() => localStorage.clear());
afterEach(() => {
    delete document.documentElement.dataset.skin;
});

describe('SiteSkinSection', () => {
    it('offers both skins, classic wood pressed by default, each with its own preview', () => {
        renderSection();
        expect(screen.getByTestId('site-skin-classic')).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByTestId('site-skin-calm')).toHaveAttribute('aria-pressed', 'false');
        expect(screen.getByTestId('site-skin-calm').querySelector('[data-skin="calm"]')).not.toBeNull();
        expect(screen.getByTestId('site-skin-classic').querySelector('[data-skin="classic"]')).not.toBeNull();
    });

    it('a click repaints the page and is remembered', () => {
        renderSection();
        fireEvent.click(screen.getByTestId('site-skin-calm'));
        expect(document.documentElement.dataset.skin).toBe('calm');
        expect(getSavedSiteSkin()).toBe('calm');
        expect(screen.getByTestId('site-skin-calm')).toHaveAttribute('aria-pressed', 'true');
        fireEvent.click(screen.getByTestId('site-skin-classic'));
        expect(document.documentElement.dataset.skin).toBe('classic');
        expect(getSavedSiteSkin()).toBe('classic');
    });

    it('the saved choice is pressed when the settings open', () => {
        localStorage.setItem('regence_site_skin', 'calm');
        renderSection();
        expect(screen.getByTestId('site-skin-calm')).toHaveAttribute('aria-pressed', 'true');
    });
});
