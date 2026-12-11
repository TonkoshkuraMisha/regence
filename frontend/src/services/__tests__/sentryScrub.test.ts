// --- FILE: frontend/src/services/__tests__/sentryScrub.test.ts ---
// Task 41.12: the page's Sentry events carry no personal data - the same masking rules as the server
// (src/core/privacy_scrub.py, tests/test_privacy_scrub.py).

import {describe, expect, it} from 'vitest';
import {MASK, scrubEvent, scrubText, scrubValue} from '../sentryScrub';

describe('scrubText', () => {
    it.each([
        ['mail to john.doe@example.org now', 'mail to j***@example.org now'],
        ['from 203.0.113.42 again', 'from 203.0.113.x again'],
        ['Authorization: Bearer abcdefghijklmnop', `Authorization: Bearer ${MASK}`],
        ['/clubs/guardian?token=Zx9_aB3&x=1', `/clubs/guardian?token=${MASK}&x=1`],
        ['jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl here', `jwt ${MASK} here`],
        ['refresh_token=abcd; theme=dark', `refresh_token=${MASK}; theme=dark`],
        ['{"token": "abc", "x": 1}', `{"token": "${MASK}", "x": 1}`],
        ['email=anna%40example.org', 'email=a***@example.org'],
    ])('masks %s', (raw, masked) => {
        expect(scrubText(raw)).toBe(masked);
    });

    it('leaves ordinary text, and masking twice changes nothing', () => {
        expect(scrubText('at 12:30:45 game 1234 move e2e4')).toBe('at 12:30:45 game 1234 move e2e4');
        const once = scrubText('a.b@example.org 198.51.100.7 token=xyz');
        expect(scrubText(once)).toBe(once);
    });
});

describe('cost and keys', () => {
    it('masks a long line in linear time (it runs on the main thread)', () => {
        const started = performance.now();
        scrubText('ab-'.repeat(40_000));
        scrubText(`a@${'b.'.repeat(40_000)}`);
        expect(performance.now() - started).toBeLessThan(1000);
    });

    it('replaces the value under a secret-like key whole', () => {
        expect(scrubValue({password: 'hunter2', refresh_token: 'r', note: 'a@b.co', token: null}))
            .toEqual({password: MASK, refresh_token: MASK, note: 'a***@b.co', token: null});
    });
});

describe('scrubEvent', () => {
    it('drops secret headers given as a list of pairs', () => {
        const event = {request: {headers: [['Authorization', 'Bearer abcdefghijkl'], ['Accept', '*/*']] as [string, string][]}};
        expect(scrubEvent(event).request.headers).toEqual([['Accept', '*/*']]);
    });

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

describe('a player name in an address (task 49.3)', () => {
    it('is masked in the page and API paths that carry one, and the routes stay', () => {
        expect(scrubText('https://regence.club/profile/Kid-1?tab=games')).toBe('https://regence.club/profile/[name]?tab=games');
        expect(scrubText('/messages/carol')).toBe('/messages/[name]');
        expect(scrubText('GET /api/v1/messages/with/bob/read')).toBe('GET /api/v1/messages/with/[name]/read');
        expect(scrubText('/api/v1/feed/user/dave')).toBe('/api/v1/feed/user/[name]');
        for (const kept of ['/profile/me', '/api/v1/profile/games/5/pgn', '/api/v1/messages/unread', '/api/v1/messages']) {
            expect(scrubText(kept)).toBe(kept);
        }
    });
});

