// --- FILE: frontend/src/components/nav/__tests__/useDocumentTitle.test.tsx ---
// The browser tab title (task 48.11): it names the page from the menu registry, follows a sub-page to its section, and
// changes with the language; a path outside the menu shows the site name alone, the home page its own title (48.25).

import {act, render} from '@testing-library/react';
import {MemoryRouter, Route, Routes, useNavigate} from 'react-router-dom';
import {afterEach, describe, expect, it} from 'vitest';
import {setLanguage, translate} from '../../../i18n';
import {NAV_GROUPS, pageLabelKey} from '../navGroups';
import {SITE_NAME, documentTitle, useDocumentTitle} from '../useDocumentTitle';

const PUZZLES = NAV_GROUPS.flatMap((group) => group.items).find((item) => item.to === '/puzzles')!;

let go: (path: string) => void = () => undefined;

function Page() {
    useDocumentTitle();
    go = useNavigate();
    return null;
}

function mount(path: string) {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes><Route path="*" element={<Page/>}/></Routes>
        </MemoryRouter>,
    );
}

afterEach(() => {
    act(() => setLanguage('en', {persist: false}));
});

describe('pageLabelKey', () => {
    it('finds the menu page, a sub-page takes its section, and outside the menu there is none', () => {
        expect(pageLabelKey('/puzzles')).toBe(PUZZLES.label);
        expect(pageLabelKey('/puzzles/')).toBe(PUZZLES.label);
        const mates = NAV_GROUPS.flatMap((group) => group.items).find((item) => item.to === '/learn/mates');
        if (mates) expect(pageLabelKey('/learn/mates/back-rank')).toBe(mates.label);
        expect(pageLabelKey('/no-such-page-anywhere')).toBeNull();
    });
});

describe('useDocumentTitle', () => {
    it('names the page, follows navigation and the language', async () => {
        mount('/puzzles');
        expect(document.title).toBe(documentTitle(translate('en', PUZZLES.label)));
        expect(document.title.endsWith(` · ${SITE_NAME}`)).toBe(true);

        await act(async () => setLanguage('uk', {persist: false}));
        expect(document.title).toBe(documentTitle(translate('uk', PUZZLES.label)));

        await act(async () => go('/no-such-page-anywhere'));
        expect(document.title).toBe(SITE_NAME);
    });

    it('the home page has the site\'s own title, not the bare name (task 48.25)', async () => {
        mount('/');
        expect(document.title).toBe(translate('en', 'nav.homeTitle'));
        expect(document.title.startsWith('regence chess')).toBe(true);
        await act(async () => setLanguage('uk', {persist: false}));
        expect(document.title).toBe(translate('uk', 'nav.homeTitle'));
    });
});
