// A game against a historical bot on the main board in a real browser: drag moves and two-click moves
// alternate, the bot replies after every move (Stockfish on the server), the board position stays correct.
// The bot spends its clock as people do (src/services/bots/think_time.py, task 39.134): the server answers at once
// and names the pause (thinking_time_ms), which the client keeps before it shows the reply (hooks/useBotGame.ts). Now
// and then that is most of a minute of a 3+2 game - 49 s at move 8 of train 188's run, where a fixed 30 s wait
// failed - so each reply is awaited for the pause its own answer named (task 39.181).

import {expect, test} from '@playwright/test';
import type {Page, Response} from '@playwright/test';
import {Chess} from 'chess.js';
import {boardPlacement, loginNewPlayer, openNewGame} from './helpers.ts';

/** Board setup → FEN placement (helpers.boardPlacement, shared with the other scenarios). */
const placement = boardPlacement;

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

/** Beyond the pause the bot named: the answer's way to the board and its redraw on a busy CI runner, ms. */
const REPLY_MARGIN_MS = 15_000;
/**
 * The whole test, ms: the bot thinks at most its clock - the new game's default 3+2, 196 s over eight replies - plus
 * the player's moves, each awaited up to 10 s, and the login.
 */
const GAME_TIMEOUT_MS = 300_000;

/** How long the bot's move is asked after the player's move at most, ms: the client asks it at once. */
const ASK_TIMEOUT_MS = 30_000;

/**
 * The bot's next move answered by POST /bots/move, or null when none comes in ASK_TIMEOUT_MS (the player's move ended
 * the game, or the page closed): started before the player's move, so the answer is never missed; a refusal the
 * client asks again after (a busy engine) is not the answer.
 */
function nextBotAnswer(page: Page): Promise<{ thinking_time_ms: number } | null> {
    const isBotMove = (r: Response) =>
        r.url().endsWith('/api/v1/bots/move') && r.request().method() === 'POST' && r.ok();
    return page.waitForResponse(isBotMove, {timeout: ASK_TIMEOUT_MS})
        .then((response) => response.json() as Promise<{ thinking_time_ms: number }>)
        .catch(() => null);
}

test('game with a bot: drag and click moves, the bot replies', async ({page, request}) => {
    test.setTimeout(GAME_TIMEOUT_MS);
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
        const botAnswer = nextBotAnswer(page);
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
        // …then the bot replies after the pause its answer named: the position changes again, and it is a legal Black
        // move of this game.
        const answer = await botAnswer;
        expect(answer, 'the server answered the bot move').not.toBeNull();
        await expect.poll(async () => (await placement(page)) !== afterOurs,
            {timeout: answer!.thinking_time_ms + REPLY_MARGIN_MS}).toBe(true);
        const reply = replyLeadingTo(game, await placement(page));
        expect(reply, 'the bot reply is a legal move of the game').toBeTruthy();
        game.move(reply!);
    }
    await page.screenshot({path: 'test-results/bot-game.png'});
});
