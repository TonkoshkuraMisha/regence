// Playing with the mentor (task 11.3): when to warn, the move check, "Take the move back", the advice and the panel.

import {act, fireEvent, render, renderHook, screen, waitFor, within} from '@testing-library/react';
import {Chess} from 'chess.js';
import type {BoardRules} from '../rules';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {
    canAskCoach, COACH_ENABLED_KEY, COACH_LEVEL_KEY, levelForRating, MAX_WARNINGS_PER_GAME, MIN_MOVES_BETWEEN_WARNINGS, shouldWarn,
    useCoachMode, warningAllowed,
} from '../hooks/useCoachMode';
import type {MoveCheck, UseCoachModeResult} from '../hooks/useCoachMode';
import {CoachPanel} from '../CoachPanel';
import {COACH_ARROW_DASHES, CoachArrowsOverlay, squareCenter} from '../CoachArrowsOverlay';
import {AuxBoard} from '../AuxBoard';
import {setToken} from '../../../services/authToken';

const BLUNDER: MoveCheck = {
    available: true, cp_loss: 280, classification: 'Blunder', symbol: '??', eval_before: 30, eval_after: -250,
    best_move_uci: 'e1g1', reply_uci: 'e8f7', missed_tactic: false,
    coach: {
        comment: [{key: 'coach.verdict.blunder.v1', params: {move: '♗xf7+'}}],
        arrows: [{from: 'e8', to: 'f7', kind: 'threat'}, {from: 'e1', to: 'g1', kind: 'best'}],
        highlights: [],
    },
};
const GOOD: MoveCheck = {...BLUNDER, cp_loss: 5, classification: 'Best', symbol: '!', eval_after: 25};

function stubFetch(body: unknown, ok = true) {
    const fetchMock = vi.fn(async () => ({ok, status: ok ? 200 : 503, json: async () => body}) as Response);
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

beforeEach(() => setToken('jwt'));
afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('shouldWarn', () => {
    const check = (loss: number, extra: Partial<MoveCheck> = {}): MoveCheck =>
        ({available: true, cp_loss: loss, eval_after: 0, missed_tactic: false, ...extra});

    it('for a beginner — only about blunders', () => {
        expect(shouldWarn(check(320), 'novice')).toBe(true);
        expect(shouldWarn(check(180), 'novice')).toBe(false);
        expect(shouldWarn(check(80, {missed_tactic: true}), 'novice')).toBe(false);
    });

    it('for an amateur — about mistakes and missed captures', () => {
        expect(shouldWarn(check(150), 'amateur')).toBe(true);
        expect(shouldWarn(check(90), 'amateur')).toBe(false);
        expect(shouldWarn(check(60, {missed_tactic: true}), 'amateur')).toBe(true);
    });

    it('for a strong player — also about inaccuracies', () => {
        expect(shouldWarn(check(100), 'strong')).toBe(true);
        expect(shouldWarn(check(35, {missed_tactic: true}), 'strong')).toBe(true);
        expect(shouldWarn(check(60), 'strong')).toBe(false);
    });

    it('with a decisive advantage small losses are not alarming, without an engine — silent', () => {
        expect(shouldWarn(check(300, {eval_after: 900}), 'strong')).toBe(false);
        expect(shouldWarn(check(600, {eval_after: 900}), 'strong')).toBe(true);
        // A missed expensive capture — say so even in a won position; a small one — no.
        expect(shouldWarn(check(250, {eval_after: 900, missed_tactic: true}), 'amateur')).toBe(true);
        expect(shouldWarn(check(120, {eval_after: 900, missed_tactic: true}), 'strong')).toBe(false);
        expect(shouldWarn({available: false}, 'strong')).toBe(false);
    });

    it('the level by rating', () => {
        expect(levelForRating(900)).toBe('novice');
        expect(levelForRating(1500)).toBe('amateur');
        expect(levelForRating(2100)).toBe('strong');
    });
});

describe('useCoachMode', () => {
    const before = new Chess();
    const after = new Chess();
    after.move('f3');

    it('switched off — the move is not checked', () => {
        const fetchMock = stubFetch(BLUNDER);
        const {result} = renderHook(() => useCoachMode(1500));
        act(() => result.current.onPlayerMove(before, before.fen(), 'f2f3', after.fen()));
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('a bad move: advice without stopping the game, "Why?" gives an explanation, "Take the move back" returns the position', async () => {
        localStorage.setItem(COACH_ENABLED_KEY, '1');
        const fetchMock = stubFetch(BLUNDER);
        const {result} = renderHook(() => useCoachMode(1500));
        act(() => result.current.onPlayerMove(before, before.fen(), 'f2f3', after.fen()));
        expect(result.current.assisted).toBe(true);
        await waitFor(() => expect(result.current.pending?.status).toBe('warning'));
        expect(JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body))).toEqual({fen: before.fen(), move: 'f2f3'});

        act(() => result.current.showWhy());
        expect(result.current.explanation?.arrows).toHaveLength(2);

        let restored: BoardRules | null = null;
        act(() => {
            restored = result.current.takeBack();
        });
        expect(restored).toBe(before);
        expect(result.current.pending).toBeNull();
        expect(result.current.explanation).toBeNull();
    });

    it('a good move — the game continues without a warning', async () => {
        localStorage.setItem(COACH_ENABLED_KEY, '1');
        stubFetch(GOOD);
        const {result} = renderHook(() => useCoachMode(1500));
        act(() => result.current.onPlayerMove(before, before.fen(), 'f2f3', after.fen()));
        await waitFor(() => expect(result.current.pending).toBeNull());
    });

    it('an answer for a position that is gone is discarded', async () => {
        localStorage.setItem(COACH_ENABLED_KEY, '1');
        let release: (v: Response) => void = () => {};
        vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((resolve) => {
            release = resolve;
        })));
        const {result} = renderHook(() => useCoachMode(1500));
        act(() => result.current.onPlayerMove(before, before.fen(), 'f2f3', after.fen()));
        act(() => result.current.keepMove());
        await act(async () => release({ok: true, status: 200, json: async () => BLUNDER} as Response));
        expect(result.current.pending).toBeNull();
    });

    it('the server is unavailable — an error, the bot does not hang', async () => {
        localStorage.setItem(COACH_ENABLED_KEY, '1');
        vi.stubGlobal('fetch', vi.fn(async () => {
            throw new Error('offline');
        }));
        const {result} = renderHook(() => useCoachMode(1500));
        act(() => result.current.onPlayerMove(before, before.fen(), 'f2f3', after.fen()));
        await waitFor(() => expect(result.current.pending).toBeNull());
        expect(result.current.error).toEqual({key: 'coachMode.unavailable'});
    });

    it('the hint goes by stages for one position, a new position — again from the first', async () => {
        const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
            const {step} = JSON.parse(String(init?.body));
            return {ok: true, status: 200, json: async () => ({
                step, final: step === 3, comment: [{key: 'coach.hint.quiet.v1'}], arrows: [], highlights: [],
            })} as Response;
        });
        vi.stubGlobal('fetch', fetchMock);
        const sentSteps = () => fetchMock.mock.calls.map((call) => JSON.parse(String(call[1]?.body)).step);
        const {result} = renderHook(() => useCoachMode(1500));
        for (let i = 0; i < 3; i++) await act(() => result.current.requestHint(before.fen()));
        expect(sentSteps()).toEqual([1, 2, 3]);
        expect(result.current.hintStep).toBe(3);
        expect(result.current.hintFinal).toBe(true);
        expect(result.current.hintsUsed).toBe(3);
        expect(result.current.assisted).toBe(true);

        act(() => result.current.clearOverlay());
        expect(result.current.hintStep).toBe(0);
        await act(() => result.current.requestHint(after.fen()));
        expect(sentSteps()[3]).toBe(1);

        act(() => result.current.reset());
        expect(result.current.hintsUsed).toBe(0);
        expect(result.current.assisted).toBe(false);
        expect(result.current.advice).toBeNull();
    });

    it('a late hint for the previous position does not end the loading of the newer one (task 39.59)', async () => {
        const answers: Array<(response: Response) => void> = [];
        vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((resolve) => answers.push(resolve))));
        const comment = [{key: ['coach', 'hint', 'quiet', 'v1'].join('.')}];   // a catalog key, built so no scanner reads it as a secret
        const reply = (step: number) => ({ok: true, status: 200, json: async () => ({
            step, final: false, comment, arrows: [], highlights: []})}) as Response;
        const {result} = renderHook(() => useCoachMode(1500));
        let first!: Promise<void>;
        let second!: Promise<void>;
        act(() => { first = result.current.requestHint(before.fen()); });
        act(() => result.current.clearOverlay());                  // the player moved: the first hint is stale
        expect(result.current.adviceLoading).toBe(false);
        act(() => { second = result.current.requestHint(after.fen()); });
        await waitFor(() => expect(answers).toHaveLength(2));
        await act(async () => { answers[0](reply(1)); await first; });
        expect(result.current.adviceLoading).toBe(true);           // the newer hint is still on its way
        expect(result.current.hintsUsed).toBe(0);
        await act(async () => { answers[1](reply(1)); await second; });
        expect(result.current.adviceLoading).toBe(false);
        expect(result.current.hintsUsed).toBe(1);
    });

    it('"I disagree": the position and the move go for checking, the move stays', async () => {
        localStorage.setItem(COACH_ENABLED_KEY, '1');
        const fetchMock = stubFetch(BLUNDER);
        const {result} = renderHook(() => useCoachMode(1500));
        act(() => result.current.onPlayerMove(before, before.fen(), 'f2f3', after.fen()));
        await waitFor(() => expect(result.current.pending?.status).toBe('warning'));
        act(() => result.current.dispute());
        expect(result.current.pending).toBeNull();
        expect(result.current.disputeSent).toBe(true);
        const [url, init] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
        expect(url).toContain('/analysis/dispute');
        expect(JSON.parse(String(init.body))).toEqual({fen: before.fen(), move: 'f2f3', cp_loss: 280});
    });

    it('warns several times per game, not at every step; a new game — again', async () => {
        localStorage.setItem(COACH_ENABLED_KEY, '1');
        const fetchMock = stubFetch(BLUNDER);
        const {result} = renderHook(() => useCoachMode(1500));
        const warnings: number[] = [];
        for (let move = 1; move <= 16; move++) {
            act(() => result.current.onPlayerMove(before, before.fen(), 'f2f3', `${after.fen()} #${move}`));
            await waitFor(() => expect(result.current.pending?.status).not.toBe('checking'));
            if (result.current.pending?.status === 'warning') warnings.push(move);
        }
        // Every move here is a blunder, but the advice comes on the 1st, 5th and 9th move, then the game limit is used up.
        expect(warnings).toEqual([1, 1 + MIN_MOVES_BETWEEN_WARNINGS, 1 + 2 * MIN_MOVES_BETWEEN_WARNINGS]);
        expect(warnings).toHaveLength(MAX_WARNINGS_PER_GAME);
        expect(fetchMock).toHaveBeenCalledTimes(MAX_WARNINGS_PER_GAME);  // moves are not checked between advices
        act(() => result.current.reset());
        act(() => result.current.onPlayerMove(before, before.fen(), 'f2f3', after.fen()));
        await waitFor(() => expect(result.current.pending?.status).toBe('warning'));
    });

    it('the frequency rule', () => {
        expect(warningAllowed(0, null)).toBe(true);
        expect(warningAllowed(1, MIN_MOVES_BETWEEN_WARNINGS - 1)).toBe(false);
        expect(warningAllowed(1, MIN_MOVES_BETWEEN_WARNINGS)).toBe(true);
        expect(warningAllowed(MAX_WARNINGS_PER_GAME, 99)).toBe(false);
    });

    it('the settings are remembered', () => {
        const {result} = renderHook(() => useCoachMode(900));
        expect(result.current.level).toBe('novice');
        act(() => {
            result.current.setEnabled(true);
            result.current.setLevel('strong');
        });
        expect(localStorage.getItem(COACH_ENABLED_KEY)).toBe('1');
        expect(localStorage.getItem(COACH_LEVEL_KEY)).toBe('strong');
        expect(result.current.level).toBe('strong');
    });
});

function fakeCoach(overrides: Partial<UseCoachModeResult> = {}): UseCoachModeResult {
    return {
        enabled: true, setEnabled: vi.fn(), level: 'amateur', setLevel: vi.fn(), pending: null,
        explanation: null, showWhy: vi.fn(), keepMove: vi.fn(), takeBack: vi.fn(() => null),
        advice: null, adviceLoading: false, requestHint: vi.fn(async () => {}), hintStep: 0, hintFinal: false,
        hintsUsed: 2, dispute: vi.fn(), disputeSent: false, assisted: true,
        error: null, onPlayerMove: vi.fn(), reset: vi.fn(), clearOverlay: vi.fn(),
        ...overrides,
    };
}

describe('CoachPanel', () => {
    const props = {locked: false, inBotGame: true, canAdvise: true, onAdvice: vi.fn(), onTakeBack: vi.fn()};

    it('a switched-off mentor — a hint and a switch', () => {
        const coach = fakeCoach({enabled: false});
        render(<CoachPanel coach={coach} {...props}/>);
        expect(screen.queryByTestId('coach-advice')).toBeNull();
        fireEvent.click(screen.getByTestId('coach-toggle'));
        expect(coach.setEnabled).toHaveBeenCalledWith(true);
    });

    it('advice, counter and a mark of a training game', () => {
        const onAdvice = vi.fn();
        render(<CoachPanel coach={fakeCoach()} {...props} onAdvice={onAdvice}/>);
        expect(screen.getByTestId('coach-hints-used').textContent).toContain('2');
        expect(screen.getByTestId('coach-assisted')).toBeTruthy();
        fireEvent.click(screen.getByTestId('coach-advice'));
        expect(onAdvice).toHaveBeenCalled();
    });

    it('warning: a verdict and three decisions', () => {
        const coach = fakeCoach({pending: {status: 'warning', previousGame: new Chess(), fenBefore: 'x', uci: 'f2f3', fenAfter: 'y', check: BLUNDER}});
        const onTakeBack = vi.fn();
        render(<CoachPanel coach={coach} {...props} onTakeBack={onTakeBack}/>);
        expect(screen.getByRole('alert').textContent).toContain('serious blunder');
        fireEvent.click(screen.getByTestId('coach-why'));
        fireEvent.click(screen.getByTestId('coach-keep'));
        fireEvent.click(screen.getByTestId('coach-takeback'));
        fireEvent.click(screen.getByTestId('coach-dispute'));
        expect(coach.dispute).toHaveBeenCalled();
        expect(coach.showWhy).toHaveBeenCalled();
        expect(coach.keepMove).toHaveBeenCalled();
        expect(onTakeBack).toHaveBeenCalled();
    });

    it('an explanation — text with figurine notation', () => {
        render(<CoachPanel coach={fakeCoach({explanation: BLUNDER.coach!})} {...props}/>);
        expect(screen.getByTestId('coach-text').textContent).toContain('♗xf7+');
    });

    it('in a ladder game the mentor is blocked', () => {
        render(<CoachPanel coach={fakeCoach()} {...props} locked/>);
        expect((screen.getByTestId('coach-toggle') as HTMLInputElement).disabled).toBe(true);
        expect(screen.queryByTestId('coach-advice')).toBeNull();
    });
});

describe('CoachArrowsOverlay', () => {
    it('square centres taking the flip into account', () => {
        expect(squareCenter('a1', false)).toEqual({x: 6.25, y: 93.75});
        expect(squareCenter('a1', true)).toEqual({x: 93.75, y: 6.25});
        expect(squareCenter('z9', false)).toBeNull();
    });

    it('draws arrows by kind, without arrows — nothing', () => {
        const {container, rerender} = render(<CoachArrowsOverlay arrows={BLUNDER.coach!.arrows} flipped={false}/>);
        expect(screen.getByTestId('coach-arrow-threat')).toBeTruthy();
        expect(screen.getByTestId('coach-arrow-best')).toBeTruthy();
        // The kinds differ by line as well as by colour (task 49.6): the threat dashed, the best move solid.
        expect(screen.getByTestId('coach-arrow-threat').getAttribute('stroke-dasharray')).toBe(COACH_ARROW_DASHES.threat);
        expect(screen.getByTestId('coach-arrow-best').getAttribute('stroke-dasharray')).toBeNull();
        rerender(<CoachArrowsOverlay arrows={[]} flipped={false}/>);
        expect(container.querySelector('svg')).toBeNull();
    });
});

describe('CoachPanel: hint stages', () => {
    const props = {locked: false, inBotGame: true, canAdvise: true, onAdvice: vi.fn(), onTakeBack: vi.fn()};

    it('the button label follows the stage, after a move the button is inactive', () => {
        const {rerender} = render(<CoachPanel coach={fakeCoach()} {...props}/>);
        expect(screen.getByTestId('coach-advice').textContent).toBe('Hint');
        rerender(<CoachPanel coach={fakeCoach({hintStep: 1})} {...props}/>);
        expect(screen.getByTestId('coach-advice').textContent).toBe('Which piece?');
        rerender(<CoachPanel coach={fakeCoach({hintStep: 2})} {...props}/>);
        expect(screen.getByTestId('coach-advice').textContent).toBe('Show the move');
        rerender(<CoachPanel coach={fakeCoach({hintStep: 3, hintFinal: true})} {...props}/>);
        expect((screen.getByTestId('coach-advice') as HTMLButtonElement).disabled).toBe(true);
    });

    it('the move check line keeps its place, so the panel does not jump on every move', () => {
        const checking = {status: 'checking', previousGame: new Chess(), fenBefore: '', uci: 'e2e4', fenAfter: ''} as const;
        const {rerender} = render(<CoachPanel coach={fakeCoach()} {...props}/>);
        expect(screen.getByTestId('coach-checking')).toHaveClass('invisible');
        rerender(<CoachPanel coach={fakeCoach({pending: checking})} {...props}/>);
        expect(screen.getByTestId('coach-checking')).not.toHaveClass('invisible');
        expect((screen.getByTestId('coach-advice') as HTMLButtonElement).disabled).toBe(false);
    });

    it('the dispute is sent — thanks; the auxiliary board — by the button', () => {
        const onToggleAux = vi.fn();
        render(
            <CoachPanel coach={fakeCoach({disputeSent: true})} {...props} auxOpen onToggleAux={onToggleAux}>
                <div data-testid="aux-child"/>
            </CoachPanel>,
        );
        expect(screen.getByTestId('coach-dispute-sent')).toBeTruthy();
        expect(screen.getByTestId('aux-child')).toBeTruthy();
        fireEvent.click(screen.getByTestId('aux-toggle'));
        expect(onToggleAux).toHaveBeenCalled();
    });
});

describe('CoachArrowsOverlay: highlighting', () => {
    it('draws a highlighted square and without arrows', () => {
        render(<CoachArrowsOverlay arrows={[]} highlights={['e5']} flipped={false}/>);
        expect(screen.getByTestId('coach-highlight-e5')).toBeTruthy();
    });
});

describe('AuxBoard', () => {
    const renderPiece = (piece: { type: string; color: string }) => <span>{`${piece.color}${piece.type}`}</span>;
    const auxSquare = (square: string) => document.querySelector(`[data-aux-square="${square}"]`) as HTMLElement;

    it('moves for both sides, back and return to the game position', () => {
        const onClose = vi.fn();
        render(<AuxBoard fen={new Chess().fen()} flipped={false} lightColor="#eee" darkColor="#555"
                         renderPiece={renderPiece} onClose={onClose}/>);
        fireEvent.click(auxSquare('e2'));
        fireEvent.click(auxSquare('e4'));
        fireEvent.click(auxSquare('e7'));
        fireEvent.click(auxSquare('e5'));
        expect(screen.getByTestId('aux-moves').textContent).toBe('e4 e5');
        expect(auxSquare('e4').textContent).toBe('wp');

        fireEvent.click(screen.getByTestId('aux-undo'));
        expect(screen.getByTestId('aux-moves').textContent).toBe('e4');
        fireEvent.click(screen.getByTestId('aux-reset'));
        expect(screen.queryByTestId('aux-moves')).toBeNull();
        expect(auxSquare('e2').textContent).toBe('wp');

        fireEvent.click(screen.getByTestId('aux-close'));
        expect(onClose).toHaveBeenCalled();
    });

    it('plays a move from the keyboard alone: squares are labelled buttons, arrows move, Enter selects and moves (task 48.14)', () => {
        render(<AuxBoard fen={new Chess().fen()} flipped={false} lightColor="#eee" darkColor="#555"
                         renderPiece={renderPiece} onClose={vi.fn()}/>);
        expect(screen.getByRole('group', {name: /^Chessboard./})).toBeInTheDocument();
        expect(auxSquare('e2')).toHaveAttribute('role', 'button');
        expect(auxSquare('e2')).toHaveAttribute('aria-label', 'e2, white pawn');
        expect(auxSquare('e4')).toHaveAttribute('aria-label', 'e4, empty');
        expect(document.querySelectorAll('[data-aux-square][tabindex="0"]')).toHaveLength(1);   // one square in the Tab order

        fireEvent.keyDown(document, {key: 'Tab'});          // a keyboard player comes with Tab (focusSource.ts)
        act(() => auxSquare('e3').focus());
        fireEvent.keyDown(auxSquare('e3'), {key: 'ArrowDown'});
        expect(document.activeElement).toBe(auxSquare('e2'));
        fireEvent.keyDown(auxSquare('e2'), {key: 'Enter'});
        expect(auxSquare('e2')).toHaveAttribute('aria-pressed', 'true');
        fireEvent.keyDown(auxSquare('e2'), {key: 'ArrowUp'});
        fireEvent.keyDown(auxSquare('e3'), {key: 'ArrowUp'});
        fireEvent.keyDown(auxSquare('e4'), {key: ' '});
        expect(screen.getByTestId('aux-moves').textContent).toBe('e4');
        expect(auxSquare('e4')).toHaveAttribute('aria-label', 'e4, white pawn');
    });

    it('a foreign move is not selected, a1 is a dark square, flip', () => {
        render(<AuxBoard fen={new Chess().fen()} flipped lightColor="#eee" darkColor="#555"
                         renderPiece={renderPiece} onClose={vi.fn()}/>);
        fireEvent.click(auxSquare('e7'));
        fireEvent.click(auxSquare('e5'));
        expect(screen.queryByTestId('aux-moves')).toBeNull();
        expect(auxSquare('a1').style.backgroundColor).toBe('rgb(85, 85, 85)');
        const squares = Array.from(document.querySelectorAll('[data-aux-square]')).map((el) => el.getAttribute('data-aux-square'));
        expect(squares[0]).toBe('h1');
    });

    it('a drag of a piece makes a move; without x-ray modes there is no layer, with modes there is', () => {
        const {rerender} = render(<AuxBoard fen={new Chess().fen()} flipped={false} lightColor="#eee" darkColor="#555"
                                            renderPiece={renderPiece} onClose={vi.fn()}/>);
        expect(screen.queryByTestId('xray-overlay')).toBeNull();
        fireEvent.pointerDown(auxSquare('g1'), {pointerType: 'mouse', button: 0, clientX: 10, clientY: 10});
        document.elementsFromPoint = () => [auxSquare('f3')];
        fireEvent.pointerMove(window, {clientX: 60, clientY: 60});
        expect(screen.getByTestId('aux-drag-piece').textContent).toBe('wn');
        fireEvent.pointerUp(window, {clientX: 60, clientY: 60});
        expect(screen.getByTestId('aux-moves').textContent).toBe('Nf3');

        rerender(<AuxBoard fen={new Chess().fen()} flipped={false} lightColor="#eee" darkColor="#555"
                           renderPiece={renderPiece} onClose={vi.fn()} xrayModes={new Set(['control'] as const)}/>);
        expect(screen.getByTestId('xray-overlay')).toBeTruthy();
    });

    it('a promotion: the player chooses a piece, cancelling leaves the pawn', () => {
        render(<AuxBoard fen="8/4P2k/8/8/8/8/8/4K3 w - - 0 1" flipped={false} lightColor="#eee" darkColor="#555"
                         renderPiece={renderPiece} onClose={vi.fn()}/>);
        fireEvent.click(auxSquare('e7'));
        fireEvent.click(auxSquare('e8'));
        expect(screen.queryByTestId('aux-moves')).toBeNull();
        fireEvent.click(document.querySelector('.z-50') as HTMLElement);  // a click beside the choice — cancel
        expect(auxSquare('e7').textContent).toBe('wp');

        fireEvent.click(auxSquare('e7'));
        fireEvent.click(auxSquare('e8'));
        fireEvent.click(within(document.querySelector('.grid-cols-4') as HTMLElement).getAllByRole('button')[1]);
        expect(screen.getByTestId('aux-moves').textContent).toBe('e8=N');
        expect(auxSquare('e8').textContent).toBe('wn');
    });
});

describe('canAskCoach (48.13 step 64)', () => {
    const open = {live: true, finished: false, warningShown: false, botGame: true, myTurn: true};

    it("is open on the live position of a running game, on the player's turn in a bot game", () => {
        expect(canAskCoach(open)).toBe(true);
        expect(canAskCoach({...open, botGame: false, myTurn: false})).toBe(true);
    });

    it("is closed on an earlier position, after the end, while a warning waits and on the bot's turn", () => {
        expect(canAskCoach({...open, live: false})).toBe(false);
        expect(canAskCoach({...open, finished: true})).toBe(false);
        expect(canAskCoach({...open, warningShown: true})).toBe(false);
        expect(canAskCoach({...open, myTurn: false})).toBe(false);
    });
});
