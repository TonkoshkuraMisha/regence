// --- FILE: frontend/src/components/nav/__tests__/pageLinks.test.tsx ---
// The head links a search engine reads (task 48.25): the canonical address of the page itself and of its language
// version, an hreflang alternate per site language, noindex for the player's own pages and for an address the site does
// not have - and PageHead keeping them in the head in step with navigation.

import {act, render} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useNavigate} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {DEFAULT_LANGUAGE, LANGUAGES} from '../../../i18n/core';
import {NotFoundPage} from '../../NotFoundPage';
import {PageHead} from '../PageHead';
import {canonicalPath, isPrivatePath, NOINDEX, pageLinks} from '../pageLinks';

const ORIGIN = 'https://regence.club';
const OTHER = LANGUAGES.find((language) => language !== DEFAULT_LANGUAGE)!;

const head = () => ({
    canonicals: Array.from(document.head.querySelectorAll('link[rel="canonical"]'), (node) => node.getAttribute('href')),
    alternates: Array.from(document.head.querySelectorAll('link[rel="alternate"][hreflang]'),
        (node) => [node.getAttribute('hreflang'), node.getAttribute('href')]),
    robots: Array.from(document.head.querySelectorAll('meta[name="robots"]'), (node) => node.getAttribute('content')),
});

describe('pageLinks', () => {
    it('names the page itself, without trailing slashes or query; the home page stays "/"', () => {
        expect(canonicalPath('/learn/')).toBe('/learn');
        expect(canonicalPath('/')).toBe('/');
        expect(canonicalPath('//')).toBe('/');
        expect(pageLinks(ORIGIN, '/learn/mates/', '?tab=x').canonical).toBe(`${ORIGIN}/learn/mates`);
        expect(pageLinks(ORIGIN, '/').canonical).toBe(`${ORIGIN}/`);
    });

    it('a language version names itself; the default language folds into the plain address', () => {
        expect(pageLinks(ORIGIN, '/learn', `?lang=${OTHER}`).canonical).toBe(`${ORIGIN}/learn?lang=${OTHER}`);
        expect(pageLinks(ORIGIN, '/learn', `?lang=${DEFAULT_LANGUAGE}`).canonical).toBe(`${ORIGIN}/learn`);
        expect(pageLinks(ORIGIN, '/learn', '?lang=xx').canonical).toBe(`${ORIGIN}/learn`);
    });

    it('gives an alternate for every site language and x-default', () => {
        expect(pageLinks(ORIGIN, '/puzzles').alternates).toEqual([
            ...LANGUAGES.map((language) => ({
                hreflang: language,
                href: language === DEFAULT_LANGUAGE ? `${ORIGIN}/puzzles` : `${ORIGIN}/puzzles?lang=${language}`,
            })),
            {hreflang: 'x-default', href: `${ORIGIN}/puzzles`},
        ]);
    });

    it('keeps the player\'s own pages out of the index, and only those', () => {
        for (const path of ['/messages', '/messages/bob', '/moderation', '/design', '/clubs/guardian',
            '/clubs/table-consent', '/clubs/join/AB12', '/challenge/XYZ', '/study/room1', '/feed/post/7']) {
            expect(isPrivatePath(path), path).toBe(true);
            expect(pageLinks(ORIGIN, path).noindex).toBe(true);
        }
        for (const path of ['/', '/learn', '/clubs', '/clubs/5', '/study', '/feed', '/messages-help', '/arenas']) {
            expect(isPrivatePath(path), path).toBe(false);
            expect(pageLinks(ORIGIN, path).noindex).toBe(false);
        }
    });
});

describe('PageHead', () => {
    let go: (path: string) => void = () => undefined;

    function Navigator() {
        go = useNavigate();
        return null;
    }

    function mount(path: string) {
        return render(
            <MemoryRouter initialEntries={[path]}>
                <PageHead/>
                <Navigator/>
                <Routes>
                    <Route path="/learn" element={null}/>
                    <Route path="/challenge/:code" element={null}/>
                    <Route path="*" element={<NotFoundPage/>}/>
                </Routes>
            </MemoryRouter>,
        );
    }

    it('keeps one canonical and one set of alternates in the head, in step with navigation', async () => {
        const origin = window.location.origin;
        const view = mount(`/learn?lang=${OTHER}`);
        expect(head().canonicals).toEqual([`${origin}/learn?lang=${OTHER}`]);
        expect(head().alternates).toHaveLength(LANGUAGES.length + 1);
        expect(head().robots).toEqual([]);

        await act(async () => go('/challenge/XYZ'));
        expect(head().canonicals).toEqual([`${origin}/challenge/XYZ`]);
        expect(head().alternates.every(([, href]) => href!.startsWith(`${origin}/challenge/XYZ`))).toBe(true);
        expect(head().robots).toEqual([NOINDEX]);

        await act(async () => go('/learn'));
        expect(head().robots).toEqual([]);

        view.unmount();
        expect(head()).toEqual({canonicals: [], alternates: [], robots: []});
    });

    it('an address the site does not have is not indexed', async () => {
        mount('/learn/no/such/page');
        expect(head().robots).toContain(NOINDEX);
        await act(async () => go('/learn'));
        expect(head().robots).toEqual([]);
    });
});
