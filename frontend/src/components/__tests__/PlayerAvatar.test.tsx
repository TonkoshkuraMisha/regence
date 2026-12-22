// Own avatars (task 18.4; task 48.30): by name until chosen; pieces of every free set and illustrated portraits; a choice
// of kind, set, picture and background; no external addresses.

import {fireEvent, render, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {AvatarPicker} from '../AvatarPicker';
import {PlayerAvatar, avatarCode} from '../PlayerAvatar';

describe('avatars', () => {
    it('by name — stable and without external addresses; the chosen one — as chosen; junk — by name', () => {
        expect(avatarCode('magnus')).toBe(avatarCode('Magnus'));
        expect(avatarCode('magnus')).toMatch(/^[wb][KQRBNP]-[0-7]$/);
        expect(avatarCode('magnus', 'bN-3')).toBe('bN-3');
        expect(avatarCode('magnus', 'https://evil/x.svg')).toBe(avatarCode('magnus'));
        render(<PlayerAvatar username="magnus" avatar="wQ-2"/>);
        const img = screen.getByTestId('player-avatar').querySelector('img')!;
        expect(img.getAttribute('src')).toBe('/assets/pieces/lewis/wQ.svg');
    });

    it('choice: a piece keeps the background, a background keeps the piece', () => {
        const onChange = vi.fn();
        render(<AvatarPicker username="magnus" value="wQ-2" onChange={onChange}/>);
        expect(screen.getByTestId('avatar-piece-wQ')).toHaveAttribute('aria-pressed', 'true');
        fireEvent.click(screen.getByTestId('avatar-piece-bN'));
        expect(onChange).toHaveBeenLastCalledWith('bN-2');
        fireEvent.click(screen.getByTestId('avatar-bg-5'));
        expect(onChange).toHaveBeenLastCalledWith('wQ-5');
    });

    it('a portrait and a piece of another set are shown from our own files', () => {
        render(<PlayerAvatar username="magnus" avatar="lorelei.07-3"/>);
        render(<PlayerAvatar username="tal" avatar="fantasy.bN-1"/>);
        const [portrait, piece] = screen.getAllByTestId('player-avatar');
        expect(portrait.querySelector('img')!.getAttribute('src')).toBe('/assets/avatars/lorelei/07.svg');
        expect(portrait).toHaveAttribute('data-avatar', 'lorelei.07-3');
        expect(piece.querySelector('img')!.getAttribute('src')).toBe('/assets/pieces/fantasy/bN.svg');
        // A code the registry does not know (a set, a number out of range) falls back to the name's piece.
        expect(avatarCode('magnus', 'lorelei.25-1')).toBe(avatarCode('magnus'));
        expect(avatarCode('magnus', 'shapes.wN-1')).toBe(avatarCode('magnus'));
    });

    it('choice: the people tab shows portraits; a portrait keeps the background; a set chip only shows its pictures', () => {
        const onChange = vi.fn();
        render(<AvatarPicker username="magnus" value="wQ-2" onChange={onChange}/>);
        expect(screen.getByTestId('avatar-kind-pieces')).toHaveAttribute('aria-pressed', 'true');
        fireEvent.click(screen.getByTestId('avatar-set-celtic'));
        expect(onChange).not.toHaveBeenCalled();
        fireEvent.click(screen.getByTestId('avatar-piece-bK'));
        expect(onChange).toHaveBeenLastCalledWith('celtic.bK-2');
        fireEvent.click(screen.getByTestId('avatar-kind-people'));
        expect(screen.getByTestId('avatar-kind-people')).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getAllByTestId(/^avatar-portrait-/)).toHaveLength(24);
        fireEvent.click(screen.getByTestId('avatar-set-micah'));
        fireEvent.click(screen.getByTestId('avatar-portrait-05'));
        expect(onChange).toHaveBeenLastCalledWith('micah.05-2');
    });

    it('a chosen portrait opens the picker on its set, and a background keeps the portrait', () => {
        const onChange = vi.fn();
        render(<AvatarPicker username="magnus" value="peeps.12-4" onChange={onChange}/>);
        expect(screen.getByTestId('avatar-set-peeps')).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByTestId('avatar-portrait-12')).toHaveAttribute('aria-pressed', 'true');
        fireEvent.click(screen.getByTestId('avatar-bg-0'));
        expect(onChange).toHaveBeenLastCalledWith('peeps.12-0');
    });
});
