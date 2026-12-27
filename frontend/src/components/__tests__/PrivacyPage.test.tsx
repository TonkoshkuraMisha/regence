// The "Privacy" page (task 23.1): all ten sections (the sixth - the Google sign-in, task 23.4; seven to ten - the edition of
// 02.12.2026, task 36.4) and the title come from the i18n catalogue; the figures match the server.
import {render, screen} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {PrivacyPage} from '../PrivacyPage';

describe('PrivacyPage', () => {
    it('shows the title and ten sections with the server figures', () => {
        render(<PrivacyPage/>);
        expect(screen.getByRole('heading', {level: 1})).toHaveTextContent('Privacy');
        expect(screen.getAllByRole('heading', {level: 2})).toHaveLength(11); // ten sections and the controller (task 49.1)
        const page = screen.getByTestId('privacy-page');
        expect(page).toHaveTextContent('90 days');
        expect(page).toHaveTextContent('12 hours'); // PLAYER_IP_TTL_S in src/api/fair_play.py
        expect(page).toHaveTextContent('Cloudflare');
    });
});
