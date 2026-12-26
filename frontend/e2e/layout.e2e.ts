/// <reference lib="dom" />
// Layout on a phone and on a wide screen, in both languages (tasks 17.6 and 17.7): the page does not scroll sideways, text
// does not overflow the screen and is not clipped in buttons, links and blocks with hidden overflow. An intentional ellipsis
// (`text-overflow: ellipsis`) and blocks with their own horizontal scroll (tables) are not errors. A native tooltip (`title`)
// that only repeats the text already on screen is an error too: it pops up as a stray box (owner remark 01.12.2026, the
// header menu). From the tablet width
// up, a board for playing or analysis (its `data-square` cells) must be wholly inside the window without scrolling
// (owner rule: board screens never scroll; the analysis page once cut the board at the window bottom). Every square of a
// position diagram (ui/MiniDiagram.tsx) is as tall as the others: the grid had no row template, so an empty rank shrank
// under the ranks with pieces on every diagram for a month (found in task 48.31). On failure a page screenshot is attached
// to the report; E2E_LAYOUT_SHOTS=1 — screenshots of all pages (for the eyes). Text hidden on purpose for screen readers
// (the `sr-only` box: 1×1 px, its content cut away by clip-path) is not checked: nobody sees it, so it cannot be clipped
// or off the screen for anyone (the game viewer's move read-out, task 49.6, is the first such text on a checked page).

import {expect, test} from '@playwright/test';
import type {Page, TestInfo} from '@playwright/test';
import {API, loginNewPlayer} from './helpers.ts';
import {languageState} from './languageState.ts';

const LANGUAGES = ['en', 'uk'] as const;
// Phones — from the narrowest common one (360 px) to a large one (430 px, task 24.2). Texts are longest on the
// narrow screen, so 360 runs in all languages; 430 in Ukrainian, to catch what breaks at the layout boundary.
const VIEWPORTS = [
    {name: 'phone', width: 360, height: 780, languages: LANGUAGES},
    {name: 'phone', width: 430, height: 932, languages: ['uk'] as const},
    {name: 'wide', width: 1600, height: 900, languages: LANGUAGES},
    // Full HD: the game page's side columns are at their widest (2xl) and the board at its largest.
    {name: 'full-hd', width: 1920, height: 1080, languages: ['en'] as const},
    // Tablet and laptop (17.11): pages between the phone and the wide screen used to go unchecked — that is how the header
    // ended up wider than the screen at 768–1366 px. One language: the layout matters here, not the text length.
    {name: 'tablet', width: 768, height: 1024, languages: ['uk'] as const},
    {name: 'laptop', width: 1366, height: 768, languages: ['uk'] as const},
    // A full-HD laptop with Windows scaling at 125% (the owner's screen, 01.12.2026): the page sees 1536 px, and the browser
    // bars leave about 730 px of height - the shortest window a board must fit, and the 2xl column-width edge.
    {name: 'laptop-125%', width: 1536, height: 730, languages: ['en'] as const},
];
// Pages without parameters and the sections that have their own first page.
const ROUTES = [
    '/', '/puzzles', '/learn', '/learn/basics', '/learn/classics', '/learn/endgames', '/learn/mates', '/train', '/train/mating', '/tools',
    '/watch', '/guess', '/train/games', '/tournaments', '/arenas', '/conferences', '/teams', '/study', '/leaderboard', '/about', '/accessibility', '/settings', '/moderation',
    '/learn/course', '/learn/glossary', '/library', '/programs', '/exam', '/workout', '/repertoire', '/play/960', '/train/structure_quiz',
    '/import', '/transparency', '/time-machine', '/masters', '/champions', '/correspondence', '/simuls', '/support', '/clubs', 'PROFILE',
    'GAME',
];
/** From this window width the board must fit the window height (phones stack the panels under the board). */
const BOARD_FIT_MIN_WIDTH = 768;

interface Problem {
    kind: 'page-scroll' | 'off-screen' | 'clipped' | 'board-cut' | 'title-dup' | 'diagram-uneven';
    text: string;
    detail: string;
}

/** Layout problems on the open page (runs in the browser). */
async function findProblems(page: Page): Promise<Problem[]> {
    return page.evaluate((boardFitMinWidth) => {
        const problems: { kind: Problem['kind']; text: string; detail: string }[] = [];
        const doc = document.documentElement;
        if (window.innerWidth >= boardFitMinWidth) {
            const cells = Array.from(document.querySelectorAll('[data-square]'))
                .map((el) => el.getBoundingClientRect()).filter((r) => r.width > 0 && r.height > 0);
            const bottom = Math.max(...cells.map((r) => r.bottom));
            if (cells.length > 0 && (bottom > window.innerHeight + 1 || Math.min(...cells.map((r) => r.top)) < -1)) {
                problems.push({kind: 'board-cut', text: '', detail: `board bottom ${Math.round(bottom)} > ${window.innerHeight}`});
            }
        }
        for (const diagram of Array.from(document.querySelectorAll('[data-testid="mini-diagram"]'))) {
            const heights = Array.from(diagram.children).map((square) => square.getBoundingClientRect().height);
            if (heights.length > 0 && Math.max(...heights) - Math.min(...heights) > 1) {
                problems.push({kind: 'diagram-uneven', text: '',
                    detail: `squares ${Math.round(Math.min(...heights))}..${Math.round(Math.max(...heights))} px tall`});
                break;
            }
        }
        for (const el of Array.from(document.querySelectorAll<HTMLElement>('[title]'))) {
            const title = (el.getAttribute('title') ?? '').trim();
            const shown = el.innerText.trim().replace(/\s+/g, ' ');
            const rect = el.getBoundingClientRect();
            if (title && shown === title && rect.width > 0 && el.scrollWidth <= el.clientWidth) {
                problems.push({kind: 'title-dup', text: title.slice(0, 60), detail: el.tagName.toLowerCase()});
            }
        }
        if (doc.scrollWidth > doc.clientWidth + 1) {
            problems.push({kind: 'page-scroll', text: '', detail: `${doc.scrollWidth} > ${doc.clientWidth}`});
        }
        const scrollsSideways = (el: Element | null): boolean => {
            for (let node = el; node && node !== document.body; node = node.parentElement) {
                const overflowX = getComputedStyle(node).overflowX;
                if ((overflowX === 'auto' || overflowX === 'scroll') && node.scrollWidth > node.clientWidth) return true;
            }
            return false;
        };
        const ownText = (el: Element) => Array.from(el.childNodes)
            .filter((n) => n.nodeType === Node.TEXT_NODE).map((n) => n.textContent ?? '').join('').trim();
        for (const el of Array.from(document.querySelectorAll('body *'))) {
            if (!(el instanceof HTMLElement)) continue;
            const text = ownText(el);
            if (!text) continue;
            const style = getComputedStyle(el);
            if (style.visibility === 'hidden' || style.display === 'none') continue;
            const rect = el.getBoundingClientRect();
            if (rect.width === 0 || rect.height === 0) continue;
            // Hidden for the eyes, kept for screen readers (Tailwind's sr-only; clip is its older form): a visible element
            // is never at most 1×1 px with its content cut away, so no text anyone sees is skipped here.
            const visuallyHidden = rect.width <= 1 && rect.height <= 1
                && (style.clipPath === 'inset(50%)' || style.clip === 'rect(0px, 0px, 0px, 0px)');
            if (visuallyHidden) continue;
            if (style.position !== 'fixed' && (rect.right > window.innerWidth + 1 || rect.left < -1) && !scrollsSideways(el)) {
                problems.push({kind: 'off-screen', text: text.slice(0, 60), detail: `${Math.round(rect.left)}..${Math.round(rect.right)} / ${window.innerWidth}`});
                continue;
            }
            if (style.textOverflow === 'ellipsis') continue;
            const clips = style.overflowX === 'hidden' || style.overflowX === 'clip';
            const control = el.matches('button, a, label, [role="button"], th, td');
            if ((clips || control) && el.scrollWidth > el.clientWidth + 2 && !scrollsSideways(el)) {
                problems.push({kind: 'clipped', text: text.slice(0, 60), detail: `${el.tagName.toLowerCase()} ${el.scrollWidth} > ${el.clientWidth}`});
            }
        }
        return problems;
    }, BOARD_FIT_MIN_WIDTH);
}

async function check(page: Page, testInfo: TestInfo, label: string, route: string): Promise<string[]> {
    await page.goto(route);
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(300);
    const problems = await findProblems(page);
    if (problems.length > 0 || process.env.E2E_LAYOUT_SHOTS === '1') {
        await testInfo.attach(`${label} ${route}`, {body: await page.screenshot({fullPage: true}), contentType: 'image/png'});
    }
    return problems.map((p) => `${label} ${route}: ${p.kind} «${p.text}» (${p.detail})`);
}

for (const language of LANGUAGES) {
    for (const viewport of VIEWPORTS.filter((v) => (v.languages as readonly string[]).includes(language))) {
        test(`layout: ${language}, ${viewport.name} ${viewport.width}px`, async ({page, request}, testInfo) => {
            test.setTimeout(240_000);
            await page.setViewportSize({width: viewport.width, height: viewport.height});
            const token = await loginNewPlayer(page, request, 'layout');
            // The language comes from the profile (task 17.7): otherwise on login it would override the browser language.
            await page.request.patch(`${API}/api/v1/profile/me/settings`, {
                data: {language}, headers: {Authorization: `Bearer ${token}`},
            });
            const me = await (await page.request.get(`${API}/api/v1/profile/me`, {headers: {Authorization: `Bearer ${token}`}})).json();
            // A finished game for the analysis page (/game/{id}), where the board once went under the window bottom.
            const saved = await page.request.post(`${API}/api/v1/bots/save-game`, {
                headers: {Authorization: `Bearer ${token}`},
                data: {
                    bot_id: 'morphy', player_color: 'white', result: '1-0',
                    moves_uci: ['e2e4', 'e7e5', 'f1c4', 'b8c6', 'd1h5', 'g8f6', 'h5f7'], base_time_ms: 300000, increment_ms: 0,
                },
            });
            const {game_id: gameId} = await saved.json();
            const failures: string[] = [];
            try {
                for (const route of ROUTES) {
                    const path = route === 'PROFILE' ? `/profile/${encodeURIComponent(me.username)}`
                        : route === 'GAME' ? `/game/${gameId}` : route;
                    failures.push(...await check(page, testInfo, `${language} ${viewport.width}`, path));
                }
            } finally {
                // The player is shared by the run, and the other scenarios are written against the English interface — restore the language.
                await page.request.patch(`${API}/api/v1/profile/me/settings`, {
                    data: {language: 'en'}, headers: {Authorization: `Bearer ${token}`},
                });
            }
            expect(failures).toEqual([]);
        });
    }
}

// The guest header (not logged in): it has more buttons than a logged-in player's, and the site name appears only from
// a certain width — at that boundary the header once overflowed the screen (380–407 px). The main run is logged in and
// does not see this, so the guest is checked separately, at all phone widths.
test('layout: guest header on phones 360–480 px', async ({browser}, testInfo) => {
    const failures: string[] = [];
    for (const width of [360, 375, 380, 390, 400, 412, 420, 430, 440, 460, 480]) {
        const context = await browser.newContext({viewport: {width, height: 800}, locale: 'en-US', storageState: languageState('en')});
        const page = await context.newPage();
        for (const route of ['/about', '/time-machine']) {
            failures.push(...await check(page, testInfo, `guest ${width}`, route));
        }
        await context.close();
    }
    expect(failures).toEqual([]);
});

// The header on tablets and laptops (768–1440 px): nobody used to check it between the phone and the wide screen,
// and it did not fit — for a guest up to ~1200 px, for a logged-in player with a long name up to 1366 px (the login button and the profile
// menu went off the screen, the page scrolled sideways). Now at these widths the menu shows icons with tooltips,
// labels appear from 1360 px (for a logged-in player the longest one from 1500 px). The interface font is the system one: in
// the CI build (Linux) it is wider than on Windows, so the thresholds are tuned to the wide font, and this test is
// their real check. The guest and the logged-in player are checked separately: their headers have different contents.
// 640–720 px is the boundary where the name and the site name appear for a logged-in player.
const HEADER_WIDTHS = [640, 700, 720, 768, 820, 1024, 1180, 1280, 1340, 1360, 1366, 1440, 1500, 1536];

test('layout: guest header on tablets and laptops 640–1440 px', async ({browser}, testInfo) => {
    test.setTimeout(240_000);
    const failures: string[] = [];
    for (const [locale, language] of [['en-US', 'en'], ['uk-UA', 'uk']] as const) {
        for (const width of HEADER_WIDTHS) {
            const context = await browser.newContext({viewport: {width, height: 800}, locale, storageState: languageState(language)});
            const page = await context.newPage();
            failures.push(...await check(page, testInfo, `guest ${locale} ${width}`, '/about'));
            await context.close();
        }
    }
    expect(failures).toEqual([]);
});

test('layout: logged-in player header on tablets and laptops 640–1440 px', async ({page, request}, testInfo) => {
    test.setTimeout(240_000);
    const token = await loginNewPlayer(page, request, 'layout');
    const failures: string[] = [];
    try {
        for (const language of ['en', 'uk']) {
            await page.request.patch(`${API}/api/v1/profile/me/settings`, {
                data: {language}, headers: {Authorization: `Bearer ${token}`},
            });
            for (const width of HEADER_WIDTHS) {
                await page.setViewportSize({width, height: 800});
                failures.push(...await check(page, testInfo, `player ${language} ${width}`, '/about'));
            }
        }
    } finally {
        await page.request.patch(`${API}/api/v1/profile/me/settings`, {
            data: {language: 'en'}, headers: {Authorization: `Bearer ${token}`},
        });
    }
    expect(failures).toEqual([]);
});
