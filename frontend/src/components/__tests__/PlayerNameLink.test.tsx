// A player's name link (PlayerNameLink.tsx, task 44.5): a visible player is a link to the profile; a player the server
// hid (null in a game list) is "Hidden player", and "?" in a PGN header - "Unknown player"; a deleted account
// ("deleted_<id>") is "Deleted player"; none of them is a link.

import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {PlayerNameLink, isHiddenPlayer, playerLabel} from '../PlayerNameLink';
import {t as translateNow} from '../../i18n';
import {isDeletedPlayer} from '../../config/players';

const renderName = (name: string | null) => render(<MemoryRouter><PlayerNameLink name={name}/></MemoryRouter>);

describe('PlayerNameLink', () => {
    it('a visible player links to the profile', () => {
        renderName('magnus');
        expect(screen.getByRole('link', {name: 'magnus'})).toHaveAttribute('href', '/profile/magnus');
    });

    it.each([[null, 'Hidden player'], ['?', 'Unknown player']])('%s is shown as "%s" without a link', (name, text) => {
        renderName(name);
        expect(screen.getByTestId('hidden-player')).toHaveTextContent(text);
        expect(screen.queryByRole('link')).not.toBeInTheDocument();
    });

    it('a deleted account is "Deleted player" without a link; a name that only looks alike is a player (task 46.9)', () => {
        renderName('deleted_17');
        expect(screen.getByTestId('deleted-player')).toHaveTextContent('Deleted player');
        expect(screen.queryByRole('link')).not.toBeInTheDocument();
        expect(playerLabel('deleted_17', translateNow)).toBe('Deleted player');
        expect(isDeletedPlayer('deleted_')).toBe(false);
        expect(isDeletedPlayer('deleted_17x')).toBe(false);
        expect(isDeletedPlayer('undeleted_17')).toBe(false);
    });

    it('playerLabel gives the table text of a hidden, unknown or visible player (task 44.5, step 2)', () => {
        expect([null, '?', 'magnus'].map((name) => playerLabel(name, translateNow))).toEqual(
            ['Hidden player', 'Unknown player', 'magnus']);
    });

    it('recognises the hidden markers only', () => {
        expect([null, undefined, '', '?'].every(isHiddenPlayer)).toBe(true);
        expect(isHiddenPlayer('?anna')).toBe(false);
    });
});
