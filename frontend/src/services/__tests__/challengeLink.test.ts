// The page of a private game invitation (task 48.13, step 60): one rule for the copied link, the invite panel's field and
// a challenge notification.

import {describe, expect, it} from 'vitest';
import {challengeLink, notificationLink} from '../social';
import type {AppNotification} from '../social';

describe('challengeLink', () => {
    it('is the invitation page, with the origin for the full link a friend opens', () => {
        expect(challengeLink('AB12')).toBe('/challenge/AB12');
        expect(challengeLink('AB12', 'https://regence.club')).toBe('https://regence.club/challenge/AB12');
    });

    it('a challenge notification leads to the same page', () => {
        const n = {id: 1, kind: 'challenge', payload: {code: 'AB12'}, created_at: null, read: false} as unknown as AppNotification;
        expect(notificationLink(n)).toBe('/challenge/AB12');
    });
});
