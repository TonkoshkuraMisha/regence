// Shared steps of the E2E scenarios.

import {expect} from '@playwright/test';
import type {APIRequestContext, Page} from '@playwright/test';
import {Chess} from 'chess.js';

export const PASSWORD = 'e2e-pass-12345';
// On the production stack the API is at the same address (nginx); against dev servers (Vite + uvicorn) it has its own address: E2E_API_URL.
export const API = process.env.E2E_API_URL ?? '';

/**
 * A fresh player name for one scenario: 3-30 characters of Latin letters, digits and _ (the registration rules). The
 * suffix comes from crypto.randomUUID, so two parallel runs never collide.
 */
export function uniqueName(prefix: string): string {
    return `${prefix}_${crypto.randomUUID().replace(/-/g, '').slice(0, 10)}`;
}

/**
 * A player for a scenario: registration and login before the page loads. Login goes through page.request: it shares the cookie with
 * the page's browser context, and the refresh cookie (task 17.5) restores the session on load. Registration
 * is limited to 5 accounts per hour from one address, so the scenarios of one run (one worker) share a single player.
 * Returns the access token — for API requests from the scenario itself.
 */
const players = new Map<string, string>();

export async function loginPage(page: Page, username: string): Promise<string> {
    const response = await page.request.post(`${API}/api/v1/auth/login`, {form: {username, password: PASSWORD}});
    expect(response.ok()).toBe(true);
    return (await response.json()).access_token as string;
}

export async function loginNewPlayer(page: Page, request: APIRequestContext, prefix: string): Promise<string> {
    let username = process.env.E2E_SHARED_PLAYER === '0' ? undefined : players.get('shared');
    if (!username) {
        username = uniqueName(prefix);
        expect((await request.post(`${API}/api/v1/auth/register`, {data: {username, password: PASSWORD, accept_terms: true}})).ok()).toBe(true);
        players.set('shared', username);
    }
    return loginPage(page, username);
}

/**
 * The "New game" dialog of the game hall (owner's scheme 18.11) at the "Start" step: the opponent is a person or a bot, the time
 * control is whichever is selected. From the first step, so as not to depend on the choice remembered by the previous game.
 */
export async function openNewGame(page: Page, who: 'human' | 'bot'): Promise<void> {
    await page.getByTestId('new-game-open').click();
    await page.getByTestId('new-game-step-who').click();
    await page.getByTestId(`new-game-who-${who}`).click();
    await page.getByTestId('new-game-next').click();
    await expect(page.getByTestId(`new-game-start-${who}`)).toBeVisible();
}

const PIECES: Record<string, string> = {wp: 'P', wn: 'N', wb: 'B', wr: 'R', wq: 'Q', wk: 'K', bp: 'p', bn: 'n', bb: 'b', br: 'r', bq: 'q', bk: 'k'};
const START_PLACEMENT = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR';

/**
 * The board's setup as a FEN placement, read from the data-piece code ("wp") of the piece images in the [data-square]
 * cells - not from the alt, which is the piece's name in words for a screen reader (task 45.19, E-13).
 */
export async function boardPlacement(page: Page): Promise<string> {
    // A string, not a function: the TypeScript config for E2E does not know DOM types (the code runs in the browser).
    const pieces = await page.evaluate(`Array.from(document.querySelectorAll('[data-square]')).map((cell) => ({
        square: cell.getAttribute('data-square') ?? '',
        piece: cell.querySelector('img[data-piece]')?.getAttribute('data-piece') ?? '',
    }))`) as { square: string; piece: string }[];
    const map = new Map(pieces.map((p) => [p.square, p.piece]));
    const rows: string[] = [];
    for (let rank = 8; rank >= 1; rank--) {
        let row = '';
        let empty = 0;
        for (const file of 'abcdefgh') {
            const symbol = PIECES[map.get(`${file}${rank}`) ?? ''];
            if (symbol) {
                row += (empty || '') + symbol;
                empty = 0;
            } else {
                empty += 1;
            }
        }
        rows.push(row + (empty || ''));
    }
    return rows.join('/');
}

/**
 * The player's first move in a bot game. Until it, the board offers "Abort game" instead of "Resign" (owner decision
 * 08.12.2026, task 44.7), and an aborted game records no result - so a scenario that needs a result (a tournament or
 * ladder game) plays one legal move first. The player's colour is the one at the bottom of the board; as Black, the
 * bot's first move is awaited. The move is clicked from the position on the board (chess.js), never a promotion.
 */
export async function playFirstMove(page: Page): Promise<void> {
    const abort = page.getByTestId('bot-abort');
    await expect(abort).toBeVisible({timeout: 30_000});
    const cell = (name: string) => page.locator(`[data-square="${name}"]`).first();
    const whiteBottom = ((await cell('a1').boundingBox())?.y ?? 0) > ((await cell('a8').boundingBox())?.y ?? 0);
    if (!whiteBottom) {
        await expect.poll(() => boardPlacement(page), {timeout: 60_000}).not.toBe(START_PLACEMENT);
    }
    const fen = `${await boardPlacement(page)} ${whiteBottom ? 'w' : 'b'} - - 0 1`;
    const move = new Chess(fen).moves({verbose: true}).find((m) => !m.promotion && !m.captured);
    expect(move, 'a legal first move on the board').toBeTruthy();
    await cell(move!.from).click();
    await cell(move!.to).click();
    await expect(abort).toBeHidden({timeout: 15_000});      // the move counted: "Resign" replaces "Abort game"
}

/**
 * Answers the site's own confirmation window (task 48.9: no browser window.confirm any more): checks the question when
 * one is given, presses "Confirm" and waits for the window to close.
 */
export async function confirmInPage(page: Page, question?: string | RegExp): Promise<void> {
    const dialog = page.getByTestId('confirm-dialog');
    await expect(dialog).toBeVisible();
    if (question) await expect(page.getByTestId('confirm-message')).toHaveText(question);
    await page.getByTestId('confirm-ok').click();
    await expect(dialog).toBeHidden();
}
