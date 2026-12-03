// --- FILE: frontend/src/services/__tests__/sentryScrub.test.ts ---
// Task 41.12: the page's Sentry events carry no personal data - the same masking rules as the server
// (src/core/privacy_scrub.py, tests/test_privacy_scrub.py).

import {describe, expect, it} from 'vitest';
import {MASK, scrubEvent, scrubText} from '../sentryScrub';

describe('scrubText', () => {
    it.each([
        ['mail to john.doe@example.org now', 'mail to j***@example.org now'],
        ['from 203.0.113.42 again', 'from 203.0.113.x again'],
        ['Authorization: Bearer abcdefghijklmnop', `Authorization: Bearer ${MASK}`],
        ['/clubs/guardian?token=Zx9_aB3&x=1', `/clubs/guardian?token=${MASK}&x=1`],
        ['jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl here', `jwt ${MASK} here`],
    ])('masks %s', (raw, masked) => {
        expect(scrubText(raw)).toBe(masked);
    });

    it('leaves ordinary text, and masking twice changes nothing', () => {
        expect(scrubText('at 12:30:45 game 1234 move e2e4')).toBe('at 12:30:45 game 1234 move e2e4');
        const once = scrubText('a.b@example.org 198.51.100.7 token=xyz');
        expect(scrubText(once)).toBe(once);
    });
});

describe('scrubEvent', () => {
    it('keeps only the user id and drops cookies and auth headers', () => {
        const event = {
            user: {id: 9, username: 'player', email: 'p@example.org', ip_address: '203.0.113.9'},
            request: {url: 'https://regence.app/verify-email?token=s3cret', cookies: {refresh: 'r'},
                headers: {Authorization: 'Bearer abcdefghijkl', 'User-Agent': 'UA'}},
            exception: {values: [{value: 'failed for p@example.org'}]},
        };
        expect(scrubEvent(event)).toEqual({
            user: {id: 9},
            request: {url: `https://regence.app/verify-email?token=${MASK}`, headers: {'User-Agent': 'UA'}},
            exception: {values: [{value: 'failed for p***@example.org'}]},
        });
    });
});
