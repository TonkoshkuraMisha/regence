// --- FILE: frontend/src/components/nav/pageLinks.ts ---
// What a search engine reads about the page it renders (task 48.25), as pure rules; PageHead.tsx renders them. The
// canonical address is the page itself: its path without trailing slashes or query, plus ?lang=<code> only for a site
// language other than the default one (i18n/core.ts) - each language version names itself, as hreflang requires, and
// ?lang=en, the default language, folds into the plain address. One hreflang alternate per site language plus x-default
// (the plain address, which follows the visitor's language). noindex for the player's own pages: messages, moderation,
// invitation and consent links, study rooms, single feed posts. index.html carries no canonical or alternates of its
// own: served on every address, a fixed one named the home page everywhere (found on the live site 19.12).

import {DEFAULT_LANGUAGE, isLanguage, LANGUAGES} from '../../i18n/core';
import type {Language} from '../../i18n/core';

/** Pages a search engine must not index: an exact path covers its sub-pages; one ending in "/" only the pages under it. */
export const PRIVATE_PATHS: readonly string[] = [
    '/messages', '/moderation', '/design', '/clubs/guardian', '/clubs/table-consent',
    '/clubs/join/', '/challenge/', '/study/', '/feed/post/',
];

/** The robots rule of a page that must stay out of the index (also the "not found" page). */
export const NOINDEX = 'noindex';

export interface PageLinks {
    canonical: string;
    alternates: {hreflang: string; href: string}[];
    noindex: boolean;
}

/** The page's path without trailing slashes; the home page stays "/". */
export function canonicalPath(pathname: string): string {
    return pathname.replace(/\/+$/, '') || '/';
}

export function isPrivatePath(pathname: string): boolean {
    const path = canonicalPath(pathname);
    return PRIVATE_PATHS.some((prefix) => (prefix.endsWith('/')
        ? path.startsWith(prefix)
        : path === prefix || path.startsWith(`${prefix}/`)));
}

/** The address of one language version: the plain address for the default language, ?lang=<code> for another. */
function languageHref(page: string, language: Language): string {
    return language === DEFAULT_LANGUAGE ? page : `${page}?lang=${language}`;
}

/** The head links of the page at `origin` + `pathname`, opened with the query `search` (only ?lang counts). */
export function pageLinks(origin: string, pathname: string, search = ''): PageLinks {
    const page = `${origin}${canonicalPath(pathname)}`;
    const asked = new URLSearchParams(search).get('lang');
    return {
        canonical: isLanguage(asked) ? languageHref(page, asked) : page,
        alternates: [
            ...LANGUAGES.map((language) => ({hreflang: language, href: languageHref(page, language)})),
            {hreflang: 'x-default', href: page},
        ],
        noindex: isPrivatePath(pathname),
    };
}
