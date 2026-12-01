// A game against a historical bot on the main board in a real browser: drag moves and two-click moves
// alternate, the bot replies after every move (Stockfish on the server), the board position stays correct.

import {expect, test} from '@playwright/test';
import type {Page} from '@playwright/test';
import {Chess} from 'chess.js';
import {loginNewPlayer, openNewGame} from './helpers.ts';

const PIECES: Record<string, string> = {wp: 'P', wn: 'N', wb: 'B', wr: 'R', wq: 'Q', wk: 'K', bp: 'p', bn: 'n', bb: 'b', br: 'r', bq: 'q', bk: 'k'};

/** Board setup (alt of the piece images) → FEN placement. */
async function placement(page: Page): Promise<string> {
    // A string, not a function: the TypeScript config for E2E does not know DOM types (the code runs in the browser).
    const pieces = await page.evaluate(`Array.from(document.querySelectorAll('[data-square]')).map((cell) => ({
        square: cell.getAttribute('data-square') ?? '',
        piece: cell.querySelector('img')?.getAttribute('alt') ?? '',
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
 * A White move of the real game (the full chess.js game is kept, so castling rights and en passant are right): a capture
 * if there is one, otherwise any; never a promotion (the promotion dialog is another test).
 */
function chooseMove(game: Chess, seed: number) {
    const moves = game.moves({verbose: true}).filter((m) => !m.promotion);
    const captures = moves.filter((m) => m.captured);
    const pool = captures.length ? captures : moves;
    return pool[seed % pool.length];
}

/** The bot's reply: the legal Black move of the real game that leads to the board shown (castling included). */
function replyLeadingTo(game: Chess, board: string) {
    return game.moves({verbose: true}).find((m) => {
        const probe = new Chess(game.fen());
        probe.move(m);
        return probe.fen().split(' ')[0] === board;
    });
}

const square = (page: Page, name: string) => page.locator(`[data-square="${name}"]`).first();

test('game with a bot: drag and click moves, the bot replies', async ({page, request}) => {
    test.setTimeout(180_000);
    await loginNewPlayer(page, request, 'bot');
    await page.goto('/');
    await openNewGame(page, 'bot');
    await page.getByRole('button', {name: '♔ White'}).first().click();
    await expect.poll(() => placement(page)).toBe('rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR');

    // The game as both sides played it, so the rules the board alone cannot show (castling rights, en passant) hold.
    // Building positions from the board alone once failed the test when the bot castled.
    const game = new Chess();
    for (let turn = 0; turn < 8; turn++) {
        if (game.isGameOver()) break;
        const before = await placement(page);
        expect(before).toBe(game.fen().split(' ')[0]);
        const move = chooseMove(game, turn * 7 + 3);
        if (turn % 2 === 0) {
            await square(page, move.from).dragTo(square(page, move.to));
        } else {
            await square(page, move.from).click();
            await square(page, move.to).click();
        }
        // White's move is visible on the board…
        await expect.poll(async () => (await placement(page)) !== before, {timeout: 10_000}).toBe(true);
        game.move({from: move.from, to: move.to});
        const afterOurs = game.fen().split(' ')[0];
        if (game.isGameOver()) break;
        // …then the bot replies: the position changes again, and it is a legal Black move of this game.
        await expect.poll(async () => (await placement(page)) !== afterOurs, {timeout: 30_000}).toBe(true);
        const reply = replyLeadingTo(game, await placement(page));
        expect(reply, 'the bot reply is a legal move of the game').toBeTruthy();
        game.move(reply!);
    }
    await page.screenshot({path: 'test-results/bot-game.png'});
});
