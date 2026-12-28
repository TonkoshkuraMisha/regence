// --- FILE: frontend/src/components/chessboard/__tests__/boardUtils.test.ts ---

import {afterEach, describe, expect, it, vi} from 'vitest';
import {Chess} from 'chess.js';
import {
    BOARD_FRAME_PX, BOARD_SIDE_COLUMNS_2XL_PX, BOARD_SIDE_COLUMNS_PX, BOARD_VERTICAL_CHROME_PX, BOARD_WIDE_VERTICAL_CHROME_PX, calculateMaterialBalance, cloneChessInstance, customStartFen, fittedBoardSize, saveBoardSize, savedBoardSize,
    getMaxViewportBoardSize, boardWidthRoomPx, MIN_BOARD_SIZE, pairHalfMoves,
    STANDARD_START_FEN, validateFen, finishedPositionResult, isPromotionMove, boardAxes, moveTargets, FILES, RANKS, isDarkSquare, takeBackPosition, tryMove, turnColor, otherColor, colorLetter, letterColor, winFor, drawnBoardPx,
} from '../boardUtils';
import {DEFAULT_TIME_CONTROL, TIME_CONTROLS} from '../../../config/timeControls';

describe('calculateMaterialBalance', () => {
    it('is even in the starting position', () => {
        const balance = calculateMaterialBalance(new Chess().board());
        expect(balance.whiteAdvantage).toBe(0);
        expect(balance.blackAdvantage).toBe(0);
        expect(balance.whiteCapturedSymbols).toEqual([]);
    });

    it('counts a captured piece for the capturing side', () => {
        const game = new Chess();
        ['e4', 'd5', 'exd5'].forEach((m) => game.move(m));
        const balance = calculateMaterialBalance(game.board());
        expect(balance.whiteAdvantage).toBe(1);
        expect(balance.whiteCapturedSymbols).toEqual(['♟']);
    });
});

describe('cloneChessInstance', () => {
    it('keeps move history and is independent of the source', () => {
        const game = new Chess();
        ['e4', 'e5', 'Nf3'].forEach((m) => game.move(m));
        const copy = cloneChessInstance(game);
        expect(copy.history()).toEqual(['e4', 'e5', 'Nf3']);
        copy.move('Nc6');
        expect(game.history()).toHaveLength(3);
    });
});

describe('time controls', () => {
    it('groups popular presets into bullet/blitz/rapid/classical with the default among them', () => {
        expect(TIME_CONTROLS.map((g) => g.category)).toEqual(['bullet', 'blitz', 'rapid', 'classical']);
        const options = TIME_CONTROLS.flatMap((g) => g.options);
        expect(options).toContain(DEFAULT_TIME_CONTROL);
        options.forEach((opt) => expect(opt.category).toBe(
            TIME_CONTROLS.find((g) => g.options.includes(opt))?.category
        ));
    });
});

describe('a game from an arbitrary start position', () => {
    const BLACK_TO_MOVE = '6k1/5ppp/8/8/8/8/5PPP/3R2K1 b - - 0 40';

    it('customStartFen tells a custom position from the ordinary setup', () => {
        expect(customStartFen(new Chess())).toBeNull();
        expect(customStartFen(new Chess(STANDARD_START_FEN))).toBeNull();
        expect(customStartFen(new Chess(BLACK_TO_MOVE))).toBe(BLACK_TO_MOVE);
    });

    it('a game clone from a position keeps the start position and the moves', () => {
        const game = new Chess(BLACK_TO_MOVE);
        game.move('Kf8');
        const copy = cloneChessInstance(game);

        expect(copy.fen()).toBe(game.fen());
        expect(customStartFen(copy)).toBe(BLACK_TO_MOVE);
        copy.undo();
        expect(copy.fen()).toBe(BLACK_TO_MOVE);
    });

    it('validateFen rejects junk, impossible and finished positions', () => {
        expect(validateFen(BLACK_TO_MOVE)).toBeNull();
        expect(validateFen(`  ${BLACK_TO_MOVE}  `)).toBeNull();
        expect(validateFen('not a fen')).toMatch(/Invalid position/);
        expect(validateFen('8/8/8/8/8/8/8/8 w - - 0 1')).toMatch(/Invalid position/);
        expect(validateFen('k7/7Q/1K6/8/8/8/8/8 b - - 0 1')).toBeNull();
        expect(validateFen('k7/Q7/1K6/8/8/8/8/8 b - - 0 1')).toMatch(/already over/);  // mate
    });

    it('pairHalfMoves: an ordinary game', () => {
        const pairs = pairHalfMoves([{san: 'e4'}, {san: 'e5'}, {san: 'Nf3'}]);
        expect(pairs).toEqual([
            {moveNumber: 1, whiteSan: 'e4', whiteIdx: 0, blackSan: 'e5', blackIdx: 1},
            {moveNumber: 2, whiteSan: 'Nf3', whiteIdx: 2},
        ]);
    });

    it('pairHalfMoves: a game starting with Black\'s move on move 40', () => {
        const pairs = pairHalfMoves([{san: 'Kf8'}, {san: 'Rd8+'}, {san: 'Ke7'}], BLACK_TO_MOVE);
        expect(pairs).toEqual([
            {moveNumber: 40, whiteIdx: -1, blackSan: 'Kf8', blackIdx: 0},
            {moveNumber: 41, whiteSan: 'Rd8+', whiteIdx: 1, blackSan: 'Ke7', blackIdx: 2},
        ]);
    });

    it('pairHalfMoves: without moves and with a White move not from the first move', () => {
        expect(pairHalfMoves([], BLACK_TO_MOVE)).toEqual([]);
        expect(pairHalfMoves([{san: 'Qa7#'}], 'k7/7Q/1K6/8/8/8/8/8 w - - 0 57')).toEqual([
            {moveNumber: 57, whiteSan: 'Qa7#', whiteIdx: 0},
        ]);
    });
});

describe('time control: the group matches the rating category on the server', () => {
    // The same rule as src/services/rating.py: the duration estimate is the base + 40 moves × the increment.
    const serverCategory = (baseMinutes: number, incSeconds: number) => {
        const estimatedSeconds = baseMinutes * 60 + 40 * incSeconds;
        if (estimatedSeconds < 180) return 'bullet';
        if (estimatedSeconds < 480) return 'blitz';
        if (estimatedSeconds < 1500) return 'rapid';
        return 'classical';
    };

    it.each(TIME_CONTROLS.flatMap((group) => group.options.map((option) => [option.id, group.category, option] as const)))(
        '%s lies in the group of the category in which the rating will change',
        (_id, groupCategory, option) => {
            expect(option.category).toBe(groupCategory);
            expect(serverCategory(option.base, option.inc)).toBe(groupCategory);
        },
    );
});

describe('fittedBoardSize — the board by the window', () => {
    it('without a saved size — the largest that fits', () => {
        expect(fittedBoardSize(null, 640)).toBe(640);
        expect(fittedBoardSize('junk', 640)).toBe(640);
    });
    it('a saved size — but not larger than the window; the window grew — the board returns to the saved one', () => {
        expect(fittedBoardSize('560', 400)).toBe(400);
        expect(fittedBoardSize('560', 900)).toBe(560);
    });
    it('a too small saved size is not used', () => {
        expect(fittedBoardSize(String(MIN_BOARD_SIZE - 1), 640)).toBe(640);
    });
});

describe('saveBoardSize — only a board made smaller by hand is remembered', () => {
    afterEach(() => localStorage.clear());

    it('a side smaller than fits is stored, the largest that fits clears it', () => {
        saveBoardSize(400, 640);
        expect(savedBoardSize()).toBe('400');
        expect(fittedBoardSize(savedBoardSize(), 900)).toBe(400);
        saveBoardSize(640, 640);
        expect(savedBoardSize()).toBeNull();
        // The window (or the page) grew: the board grows with it.
        expect(fittedBoardSize(savedBoardSize(), 900)).toBe(900);
    });

    it('a size saved under the old key does not cap the board', () => {
        localStorage.setItem('regence_board_size', '500');
        expect(savedBoardSize()).toBeNull();
        expect(fittedBoardSize(savedBoardSize(), 640)).toBe(640);
    });
});

describe('getMaxViewportBoardSize — the board takes the window height left after the markup around it', () => {
    function windowOf(width: number, height: number) {
        vi.stubGlobal('innerWidth', width);
        vi.stubGlobal('innerHeight', height);
    }

    afterEach(() => vi.unstubAllGlobals());

    it('a laptop window (1531 x 706 at 125 % scaling) is limited by height; the player bars beside the board free it', () => {
        windowOf(1531, 706);
        expect(getMaxViewportBoardSize()).toBe(706 - BOARD_WIDE_VERTICAL_CHROME_PX);
        // A square is at least 79 px there (99 physical; 58 before 29.11, smaller than lichess 59 and chess.com 67).
        expect((getMaxViewportBoardSize() - 2 * BOARD_FRAME_PX) / 8).toBeGreaterThanOrEqual(79);
    });

    it('the board row\'s width: the window less the side columns (wider ones from 1536 px), narrower less the margins', () => {
        // Something beside the board (the game viewer's evaluation bar) takes its room out of this (useMainBoardSide).
        windowOf(1366, 768);
        expect(boardWidthRoomPx()).toBe(1366 - 690);
        windowOf(1600, 900);
        expect(boardWidthRoomPx()).toBe(1600 - 930);
        windowOf(768, 1024);
        expect(boardWidthRoomPx()).toBe(768 - 24);
    });

    it('a narrow window keeps the height of the bars above and below the board', () => {
        windowOf(1024, 900);
        expect(getMaxViewportBoardSize()).toBe(900 - BOARD_VERTICAL_CHROME_PX);
    });

    it('a narrow wide screen is limited by the side columns; never below the minimum', () => {
        windowOf(1300, 1200);
        expect(getMaxViewportBoardSize()).toBe(1300 - BOARD_SIDE_COLUMNS_PX);
        windowOf(1300, 300);
        expect(getMaxViewportBoardSize()).toBe(MIN_BOARD_SIZE);
    });

    it('from 1536 px the side columns are wider: the board leaves them their room (the right column went off-screen at 1600 px)', () => {
        windowOf(1600, 1200);
        expect(getMaxViewportBoardSize()).toBe(1600 - BOARD_SIDE_COLUMNS_2XL_PX);
        windowOf(1535, 1200);
        expect(getMaxViewportBoardSize()).toBe(1535 - BOARD_SIDE_COLUMNS_PX);
    });
});

describe('isPromotionMove (48.13 step 32)', () => {
    it('a pawn reaching the last rank promotes, for its own colour only', () => {
        expect(isPromotionMove({type: 'p', color: 'w'}, 'e8')).toBe(true);
        expect(isPromotionMove({type: 'p', color: 'b'}, 'a1')).toBe(true);
        expect(isPromotionMove({type: 'p', color: 'w'}, 'e1')).toBe(false);
        expect(isPromotionMove({type: 'p', color: 'b'}, 'a8')).toBe(false);
        expect(isPromotionMove({type: 'p', color: 'w'}, 'e7')).toBe(false);
        expect(isPromotionMove({type: 'q', color: 'w'}, 'e8')).toBe(false);
    });
});

describe('finishedPositionResult (48.13 step 32)', () => {
    it('mate is won by the side that gave it', () => {
        const mated = new Chess();
        ['f3', 'e5', 'g4', 'Qh4#'].forEach((san) => mated.move(san));
        expect(finishedPositionResult(mated)).toBe('0-1');
        expect(finishedPositionResult(new Chess('7k/6Q1/6K1/8/8/8/8/8 b - - 0 1'))).toBe('1-0');
    });

    it('any other finished position is a draw', () => {
        expect(finishedPositionResult(new Chess('7k/5Q2/6K1/8/8/8/8/8 b - - 0 1'))).toBe('1/2-1/2');   // stalemate
    });
});

describe('boardAxes (48.13 step 34)', () => {
    it("White's view: rank 8 on top, file a on the left; flipped - the reverse", () => {
        expect(boardAxes(false)).toEqual({ranks: RANKS, files: FILES});
        expect(boardAxes(true)).toEqual({ranks: ['1', '2', '3', '4', '5', '6', '7', '8'], files: ['h', 'g', 'f', 'e', 'd', 'c', 'b', 'a']});
        expect(FILES[0]).toBe('a');                                   // the shared constants are not reversed in place
        expect(RANKS[0]).toBe('8');
    });
});

describe('moveTargets (48.13 step 34)', () => {
    it("the squares the piece can go to; none for an empty square or a piece not on move", () => {
        const start = new Chess();
        expect(moveTargets(start, 'g1')).toEqual(new Set(['f3', 'h3']));
        expect(moveTargets(start, 'e2')).toEqual(new Set(['e3', 'e4']));
        expect(moveTargets(start, 'e4').size).toBe(0);
        expect(moveTargets(start, 'e7').size).toBe(0);
    });

    it('an invalid square gives no targets instead of an error', () => {
        expect(moveTargets(new Chess(), 'z9').size).toBe(0);
    });
});

describe('isDarkSquare (48.13 step 45)', () => {
    it('a1 and h8 are dark, h1 and a8 light, and the shade alternates', () => {
        expect(isDarkSquare('a1')).toBe(true);
        expect(isDarkSquare('h8')).toBe(true);
        expect(isDarkSquare('h1')).toBe(false);
        expect(isDarkSquare('a8')).toBe(false);
        expect(isDarkSquare('e4')).toBe(false);
        expect(isDarkSquare('d4')).toBe(true);
    });

    it('half of the 64 squares are dark', () => {
        const dark = FILES.flatMap((f) => RANKS.map((r) => `${f}${r}`)).filter(isDarkSquare);
        expect(dark).toHaveLength(32);
    });
});

describe('tryMove (48.13 step 94)', () => {
    it('a legal move: the new position on a copy, the original unchanged', () => {
        const g = new Chess();
        const played = tryMove(g, {from: 'e2', to: 'e4'});
        expect(played?.move.san).toBe('e4');
        expect(played?.next.history()).toEqual(['e4']);
        expect(g.history()).toEqual([]);
        expect(tryMove(g, 'Nf3')?.move.san).toBe('Nf3');
    });

    it('an illegal move gives null instead of throwing, and the original stays as it was', () => {
        const g = new Chess();
        g.move('e4');
        expect(tryMove(g, {from: 'e2', to: 'e4'})).toBeNull();
        expect(tryMove(g, 'Qh5')).toBeNull();
        expect(g.history()).toEqual(['e4']);
    });

    it('a promotion probe: legal onto the last rank, null when the pawn cannot go there', () => {
        const g = new Chess('8/4P3/8/8/8/8/8/k6K w - - 0 1');
        expect(tryMove(g, {from: 'e7', to: 'e8', promotion: 'q'})?.move.promotion).toBe('q');
        expect(tryMove(g, {from: 'e7', to: 'd8', promotion: 'q'})).toBeNull();
    });
});

describe('takeBackPosition (48.13 step 48)', () => {
    const played = (sans: string[]) => {
        const g = new Chess();
        sans.forEach((san) => g.move(san));
        return g;
    };

    it('the free board takes back one half-move and leaves the game as it was', () => {
        const g = played(['e4', 'e5']);
        expect(takeBackPosition(g, false, 'white').history()).toEqual(['e4']);
        expect(g.history()).toEqual(['e4', 'e5']);
    });

    it("a bot game takes back the bot's reply too, so the player is to move", () => {
        expect(takeBackPosition(played(['e4', 'e5']), true, 'white').history()).toEqual([]);
        expect(takeBackPosition(played(['e4', 'e5', 'Nf3']), true, 'black').history()).toEqual(['e4']);
    });

    it("one half-move when the bot has not replied yet, or the player's move was the only one", () => {
        expect(takeBackPosition(played(['e4', 'e5', 'Nf3']), true, 'white').history()).toEqual(['e4', 'e5']);
        expect(takeBackPosition(played(['e4']), true, 'black').history()).toEqual([]);
    });
});

describe('turnColor and otherColor (48.13 step 51)', () => {
    it('names the side to move and the other colour', () => {
        const g = new Chess();
        expect(turnColor(g)).toBe('white');
        g.move('e4');
        expect(turnColor(g)).toBe('black');
        expect(otherColor('white')).toBe('black');
        expect(otherColor('black')).toBe('white');
    });
});

describe('colorLetter and letterColor (48.13 step 69)', () => {
    it("turn a colour into chess.js's letter and back; any other letter reads as black, as the FEN field did", () => {
        expect(colorLetter('white')).toBe('w');
        expect(colorLetter('black')).toBe('b');
        expect(letterColor('w')).toBe('white');
        expect(letterColor('b')).toBe('black');
        expect(letterColor('')).toBe('black');
    });
});

describe('winFor (48.13 step 72)', () => {
    it("is the PGN result of the colour's win", () => {
        expect(winFor('white')).toBe('1-0');
        expect(winFor('black')).toBe('0-1');
    });
});

describe('drawnBoardPx (48.13 step 74)', () => {
    it('keeps the chosen size inside the window less its margins, and inside the measured height above the minimum', () => {
        expect(drawnBoardPx(600, null, 24, null)).toBe(600);
        expect(drawnBoardPx(600, 500, 24, null)).toBe(476);
        expect(drawnBoardPx(600, 1000, 24, 450)).toBe(450);
        expect(drawnBoardPx(600, 1000, 24, 100)).toBe(MIN_BOARD_SIZE);
        expect(drawnBoardPx(200, 1000, 24, 100)).toBe(200);
    });
});
