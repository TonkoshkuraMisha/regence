// --- FILE: frontend/src/components/study/StudyPages.tsx ---
// Joint review and a coach session (task 17.3). /study - create a room, join by code, own materials;
// /study/:code - the room: the host drives the board (moves, arrows of four colours, light and dark highlights, "ghost",
// position by FEN), asks a question (a move on their own board or a choice of variants, with a timer) and accumulates session steps into a lesson of the
// school format (14.1): download JSON or save as a club material. Students see the board (polling every POLL_MS), answer, chat.
// Data - services/study.ts (/api/v1/study, signed-in only; the room lives in Redis, src/services/study_room.py).
// Routes /study and /study/:code (App.tsx). Lessons are validated by content/lessons/validate.ts before download and saving.
// StudyLobby - entry (create a room, enter a code, own materials with their count and a delete button - task 39.240); StudyRoomPage - the host's and student's room;
// lessonProblems - lesson format errors (empty - the lesson can be downloaded or saved).
// A room that is gone or closed by a block with the host (task 39.92) stops the polling and shows the refusal.
// Layout: the room's board is the main board (board/MainBoardLayout.tsx, task 48.40).

import {useCallback, useEffect, useRef, useState} from 'react';
import {useNavigate, useParams} from 'react-router-dom';
import {Chess} from 'chess.js';
import {Download, Eraser, Presentation, Send, Trash2} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage, UiError} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {MessageReportButton} from '../social/Civility';
import {playerLabel} from '../PlayerNameLink';
import {downloadText} from '../../services/pgnExport';
import {isMaterialGone, studyApi} from '../../services/study';
import {useKidMode} from '../../services/kidMode';
import type {ArrowColor, StudyBoard, StudyRoom} from '../../services/study';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {MainBoardLayout} from '../board/MainBoardLayout';
import {validateLesson} from '../../content/lessons/validate';
import type {CourseInfo, Lesson} from '../../content/lessons/format';
import {ReservedSlot} from '../ReservedSlot';
import {showFailure} from '../../services/failures';
import {buttonClasses} from '../ui/Button';
import {GuestNotice} from '../GuestNotice';
import {moveUci, uciMove, uciSquares} from '../../services/uci';
import {AnswerMark} from '../ui/AnswerMark';
import {BackLink} from '../nav/BackBar';

/** Room state polling period, ms: the room has no WebSocket broadcast. */
export const POLL_MS = 1000;
// Refusals the next poll would only repeat (task 39.92): the room is gone, or a block with the host closed it. The page
// stops polling and shows the refusal instead of the stale room.
const ROOM_CLOSED_KEYS: ReadonlySet<string> = new Set(['serverErrors.study_room_not_found', 'serverErrors.contact_you_blocked']);

/** Whether a failed poll means the room is closed to this player for good, not a passing network error. */
function closesRoom(err: unknown): boolean {
    return err instanceof UiError && 'key' in err.ui && ROOM_CLOSED_KEYS.has(err.ui.key);
}
/** Host arrow colours; order is the order of the colour picker buttons. */
const COLORS: ArrowColor[] = ['green', 'red', 'blue', 'yellow'];
/** Host tool: moving a piece, an arrow, or a light/dark square highlight. */
type Tool = 'move' | 'arrow' | 'light' | 'dark';
/** Service course "club" under which the session lesson is validated (it is not in the course catalogue). */
const CLUB_COURSE: CourseInfo = {id: 'club', order: 1, title: {en: 'Club', uk: 'Club'}, summary: {en: '', uk: ''}};
/** How many of the last session questions go into the lesson exam. */
const MAX_EXAM = 5;

/** Lesson from the session steps (format 14.1): all steps in order, session questions (up to MAX_EXAM last) form the exam. */
export function sessionLesson(code: string, title: string, steps: Record<string, unknown>[]): Lesson {
    const name = title || code;
    const questions = steps.filter((s) => s.type === 'choice' || s.type === 'find_move');
    return {
        id: `club-${code}`.toLowerCase(), course: 'club', order: 1, title: {en: name, uk: name},
        summary: {en: name, uk: name}, steps, exam: questions.slice(-MAX_EXAM),
    } as unknown as Lesson;
}

export function lessonProblems(lesson: Lesson): string[] {
    return validateLesson(lesson, [CLUB_COURSE]);
}

/** Lesson step from the board (format 14.1): the host's text is the same in both languages - it is their own text. */
export function lessonStep(board: StudyBoard, note: string) {
    const text = {en: note, uk: note};
    return {
        type: 'text', fen: board.fen, text,
        ...(board.arrows.length ? {arrows: board.arrows.map((a) => ({from: a.from, to: a.to, color: a.color}))} : {}),
        ...(board.highlights.length ? {highlights: board.highlights.map((h) => h.square)} : {}),
    };
}

export function StudyLobby() {
    const {t} = useI18n();
    const navigate = useNavigate();
    const [code, setCode] = useState('');
    const [materials, setMaterials] = useState<{ id: number; title: string }[]>([]);
    const [maxMaterials, setMaxMaterials] = useState(0);
    const [error, setError] = useState<UiMessage | null>(null);
    useEffect(() => {
        if (getToken()) studyApi.materials().then((r) => {
            setMaterials(r?.materials ?? []);
            setMaxMaterials(r?.max ?? 0);
        }).catch(showFailure('common.networkError'));
    }, []);
    const [deleting, setDeleting] = useState<number | null>(null);
    const drop = (id: number) => setMaterials((list) => list.filter((m) => m.id !== id));
    // A material already gone (a second click, another tab) is what the player asked for: it leaves the list quietly.
    const remove = (id: number) => {
        setDeleting(id);
        return studyApi.deleteMaterial(id).then(() => drop(id))
            .catch((err) => (isMaterialGone(err) ? drop(id) : setError(errorMessage(err, 'common.networkError'))))
            .finally(() => setDeleting(null));
    };
    if (!getToken()) return <div className="w-full max-w-md mx-auto p-4"><GuestNotice text="study.loginRequired"/></div>;
    const create = () => studyApi.create().then((room) => navigate(`/study/${room.code}`))
        .catch((err) => setError(errorMessage(err, 'common.networkError')));
    return (
        <div className="w-full max-w-3xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="study-lobby">
            <header className="flex items-center gap-2">
                <Presentation className="text-amber-400"/>
                <h1 className="text-2xl font-bold text-amber-200">{t('study.title')}</h1>
            </header>
            <p className="text-boxwood/85">{t('study.intro')}</p>
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            <div className="flex flex-wrap gap-3 items-end">
                <button type="button" onClick={() => void create()} data-testid="study-create"
                        className={buttonClasses('primary', 'lg')}>{t('study.create')}</button>
                <form className="flex gap-2 items-end" onSubmit={(e) => {
                    e.preventDefault();
                    if (code.trim()) navigate(`/study/${code.trim()}`);
                }}>
                    <label className="flex flex-col text-sm gap-1">{t('study.code')}
                        <input value={code} onChange={(e) => setCode(e.target.value)} maxLength={12} data-testid="study-code"
                               className="field px-2 py-1 w-36 font-mono"/>
                    </label>
                    <button type="submit" className={buttonClasses('secondary', 'md')}>{t('study.join')}</button>
                </form>
            </div>
            {materials.length > 0 && (
                <section>
                    <h2 className="font-bold text-amber-200 mb-1">
                        {t('study.materials')}{' '}
                        <span className="text-sm font-normal text-boxwood/85" data-testid="study-materials-count">
                            {t('study.materialsCount', {n: materials.length, max: maxMaterials})}
                        </span>
                    </h2>
                    <ul className="text-sm list-disc list-inside">{materials.map((m) => (
                        <li key={m.id}>
                            {m.title}{' '}
                            <button type="button" onClick={() => void remove(m.id)} data-testid="study-material-delete"
                                    disabled={deleting === m.id}
                                    aria-label={t('study.deleteMaterial', {title: m.title})}
                                    title={t('study.deleteMaterial', {title: m.title})}
                                    className="align-middle text-boxwood/85 hover:text-rose-300">
                                <Trash2 size={13} aria-hidden="true"/>
                            </button>
                        </li>
                    ))}</ul>
                </section>
            )}
        </div>
    );
}

export function StudyRoomPage() {
    const {t} = useI18n();
    const {code = ''} = useParams<{ code: string }>();
    const [room, setRoom] = useState<StudyRoom | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [tool, setTool] = useState<Tool>('move');
    const [color, setColor] = useState<ArrowColor>('green');
    const [arrowFrom, setArrowFrom] = useState<string | null>(null);
    const [message, setMessage] = useState('');
    // Kid mode (task 23.1): the room chat is off - the server sends it empty and refuses messages.
    const kidMode = useKidMode();
    const [fenInput, setFenInput] = useState('');
    const [note, setNote] = useState('');
    const [steps, setSteps] = useState<Record<string, unknown>[]>([]);
    const [question, setQuestion] = useState({kind: 'choice' as 'choice' | 'move', prompt: '', options: '', correct: '0', seconds: 60});
    const [now, setNow] = useState(() => Date.now());
    const version = useRef(0);

    const apply = useCallback((next: StudyRoom | null) => {
        if (!next) return;
        version.current = next.version;
        setRoom(next);
    }, []);

    useEffect(() => {
        let timer = 0;
        const tick = () => studyApi.poll(code, version.current).then(apply).catch((err) => {
            setError(errorMessage(err, 'common.networkError'));
            if (closesRoom(err)) {
                window.clearInterval(timer);
                setRoom(null);
            }
        });
        void tick();
        timer = window.setInterval(() => {
            void tick();
            setNow(Date.now());
        }, POLL_MS);
        return () => window.clearInterval(timer);
    }, [code, apply]);

    if (!getToken()) return <div className="w-full max-w-md mx-auto p-4"><GuestNotice text="study.loginRequired"/></div>;
    if (!room) return error ? <p role="alert" className="p-4 text-rose-300">{renderUiMessage(error, t)}</p> : null;

    const host = room.is_host;
    const board = room.board;
    const run = (action: Promise<StudyRoom | null>) => action.then(apply).catch((err) => setError(errorMessage(err, 'common.networkError')));
    const push = (next: Partial<StudyBoard>) => run(studyApi.setBoard(code, {...board, ...next}));
    const question_ = room.question;
    const open = question_ && !question_.revealed && question_.deadline * 1000 > now;
    const secondsLeft = question_ ? Math.max(0, Math.ceil(question_.deadline - now / 1000)) : 0;

    const onMove = (uci: string) => {
        if (!host) {
            if (open && question_?.kind === 'move' && room.my_answer === undefined) void run(studyApi.answer(code, uci));
            return;
        }
        const game = new Chess(board.fen);
        try {
            game.move(uciMove(uci, 'q'));
        } catch {
            return;
        }
        void push({fen: game.fen(), last_move: uci, arrows: [], highlights: [], ghost: null});
    };

    const onSquare = (square: string) => {
        if (tool === 'arrow') {
            if (!arrowFrom) {
                setArrowFrom(square);
                return;
            }
            const exists = board.arrows.some((a) => a.from === arrowFrom && a.to === square);
            const arrows = exists ? board.arrows.filter((a) => !(a.from === arrowFrom && a.to === square))
                : [...board.arrows, {from: arrowFrom, to: square, color}];
            setArrowFrom(null);
            if (arrowFrom !== square) void push({arrows});
            return;
        }
        const tone = tool === 'dark' ? 'dark' : 'light';
        const has = board.highlights.some((h) => h.square === square);
        void push({highlights: has ? board.highlights.filter((h) => h.square !== square) : [...board.highlights, {square, tone}]});
    };

    const ask = () => {
        const game = new Chess(board.fen);
        let correct: number | string[];
        let options: string[] | undefined;
        if (question.kind === 'choice') {
            options = question.options.split('\n').map((o) => o.trim()).filter(Boolean);
            correct = Number(question.correct);
        } else {
            correct = question.correct.split(/[ ,]+/).filter(Boolean).flatMap((san) => {
                try {
                    const move = new Chess(board.fen).move(san);
                    return [moveUci(move)];
                } catch {
                    return [];
                }
            });
        }
        void run(studyApi.ask(code, {kind: question.kind, prompt: question.prompt, options, correct, seconds: question.seconds}));
        // A question is also a lesson step: a choice of variant or finding a move (format 14.1).
        const text = {en: question.prompt, uk: question.prompt};
        setSteps((list) => [...list, question.kind === 'choice'
            ? {type: 'choice', fen: board.fen, text, options: (options ?? []).map((o, i) => ({text: {en: o, uk: o}, correct: i === correct}))}
            : {type: 'find_move', fen: game.fen(), text, line: [{answers: correct}]}]);
    };

    const lesson = () => sessionLesson(code, note, steps);
    const lessonReady = steps.length > 0 && lessonProblems(lesson()).length === 0;
    const hasQuestion = steps.some((s) => s.type === 'choice' || s.type === 'find_move');

    const arrows = board.arrows.map((a) => ({from: a.from, to: a.to, color: a.color}));
    const lastMove = board.last_move ? uciSquares(board.last_move) : null;
    const answers = Object.values(room.answers ?? {});

    return (
        // The room's board is the main board, as in a game (task 48.40): the room's line on the left, the line, the
        // questions and the participants on the right.
        <div className="contents" data-testid="study-room">
            <MainBoardLayout
                testId="study-board"
                orientation="white"
                players="sides"
                board={(sidePx) => (
                    <PuzzleBoard sidePx={sidePx} fen={board.fen} orientation="white" onMove={onMove} lastMove={lastMove} arrows={arrows}
                                 interactive={host || Boolean(open && question_?.kind === 'move' && room.my_answer === undefined)}
                                 onSquare={host && tool !== 'move' ? onSquare : undefined}
                                 highlights={[...board.highlights.filter((h) => h.tone === 'light').map((h) => h.square), ...(arrowFrom ? [arrowFrom] : [])]}
                                 darkHighlights={board.highlights.filter((h) => h.tone === 'dark').map((h) => h.square)}
                                 ghost={board.ghost}/>
                )}
                left={(
                    <div className="flex flex-col gap-3 text-boxwood-light">
                        <BackLink/>
                        <div className="flex flex-wrap items-baseline justify-between gap-2">
                            <span className="text-sm" data-testid="study-header">
                                {t('study.roomLine', {code: room.code, host: playerLabel(room.host, t)})} · {t('study.present', {n: room.participants.length})}
                            </span>
                        </div>
                        <ReservedSlot>
                            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
                        </ReservedSlot>
                    </div>
                )}
                right={(
                    <div className="min-w-0 text-boxwood-light flex-1 w-full flex flex-col gap-3 text-sm">
                        {host && (
                            <div className="flex flex-wrap gap-1.5 text-sm" data-testid="study-tools">
                                {(['move', 'arrow', 'light', 'dark'] as const).map((key) => (
                                    <button key={key} type="button" aria-pressed={tool === key} onClick={() => {
                                        setTool(key);
                                        setArrowFrom(null);
                                    }} data-testid={`tool-${key}`}
                                            className={`px-2 py-1 rounded border ${tool === key ? 'bg-amber-800 border-amber-400' : 'bg-black/30 border-amber-900/50'}`}>
                                        {t(`study.tools.${key}`)}
                                    </button>
                                ))}
                                {tool === 'arrow' && COLORS.map((c) => (
                                    <button key={c} type="button" aria-pressed={color === c} onClick={() => setColor(c)} aria-label={t(`study.colors.${c}`)}
                                            className={`w-6 h-6 rounded-full border-2 ${color === c ? 'border-white' : 'border-transparent'}`}
                                            style={{background: {green: '#16a34a', red: '#dc2626', blue: '#2563eb', yellow: '#eab308'}[c]}}/>
                                ))}
                                <button type="button" onClick={() => void push({arrows: [], highlights: [], ghost: null})}
                                        className={buttonClasses('secondary', 'sm')}>
                                    <Eraser size={13}/> {t('study.clear')}
                                </button>
                            </div>
                        )}
                        {host && (
                            <form className="flex gap-2 text-sm" onSubmit={(e) => {
                                e.preventDefault();
                                if (fenInput.trim()) void push({fen: fenInput.trim(), last_move: null, arrows: [], highlights: [], ghost: null});
                            }}>
                                <input value={fenInput} onChange={(e) => setFenInput(e.target.value)} placeholder="FEN" data-testid="study-fen"
                                       className="field flex-1 px-2 py-1 font-mono text-xs"/>
                                <button type="submit" className={buttonClasses('secondary', 'sm')}>{t('study.setPosition')}</button>
                            </form>
                        )}
                        {question_ && (
                            <section className="bg-amber-900/30 border border-amber-600 rounded p-3 flex flex-col gap-2" data-testid="study-question">
                                <p className="font-bold">{question_.prompt || t(question_.kind === 'move' ? 'study.findMove' : 'study.chooseAnswer')}</p>
                                {open && <p className="font-mono text-amber-300">{t('study.secondsLeft', {n: secondsLeft})}</p>}
                                {question_.kind === 'choice' && question_.options?.map((o, i) => (
                                    <button key={i} type="button" disabled={host || !open || room.my_answer !== undefined}
                                            onClick={() => void run(studyApi.answer(code, i))} data-testid={`option-${i}`}
                                            className={`text-left px-2 py-1 rounded border ${question_.revealed && question_.correct === i ? 'border-emerald-400' : 'border-amber-900/60'} bg-black/30 disabled:opacity-70`}>
                                        <AnswerMark verdict={question_.revealed && question_.correct === i ? 'right' : null}/>
                                        {o || t('study.optionN', {n: i + 1})}
                                    </button>
                                ))}
                                {!host && room.my_answer !== undefined && <p data-testid="study-answered">{t('study.answered')}</p>}
                                {host && (
                                    <>
                                        <p data-testid="study-answers">{t('study.answers', {n: answers.length, right: answers.filter((a) => a.correct).length})}</p>
                                        {!question_.revealed && (
                                            <button type="button" onClick={() => void run(studyApi.reveal(code))} className={buttonClasses('primary', 'sm', 'self-start')}>
                                                {t('study.reveal')}
                                            </button>
                                        )}
                                    </>
                                )}
                            </section>
                        )}
                        {host && (
                            <section className="bg-black/30 rounded p-3 flex flex-col gap-2" data-testid="study-ask">
                                <h3 className="font-bold text-amber-200">{t('study.newQuestion')}</h3>
                                <select value={question.kind} onChange={(e) => setQuestion({...question, kind: e.target.value as 'choice' | 'move'})}
                                        className="field px-2 py-1 self-start" data-testid="question-kind">
                                    <option value="choice">{t('study.kindChoice')}</option>
                                    <option value="move">{t('study.kindMove')}</option>
                                </select>
                                <input value={question.prompt} onChange={(e) => setQuestion({...question, prompt: e.target.value})}
                                       placeholder={t('study.prompt')} maxLength={300} className="field px-2 py-1" data-testid="question-prompt"/>
                                {question.kind === 'choice' ? (
                                    <>
                                        <textarea value={question.options} onChange={(e) => setQuestion({...question, options: e.target.value})} rows={3}
                                                  placeholder={t('study.optionsHint')} className="field px-2 py-1" data-testid="question-options"/>
                                        <label className="flex items-center gap-2">{t('study.correctNumber')}
                                            <input type="number" min={1} value={Number(question.correct) + 1} data-testid="question-correct"
                                                   onChange={(e) => setQuestion({...question, correct: String(Math.max(0, Number(e.target.value) - 1))})}
                                                   className="field px-2 py-1 w-16"/>
                                        </label>
                                    </>
                                ) : (
                                    <input value={question.correct} onChange={(e) => setQuestion({...question, correct: e.target.value})}
                                           placeholder={t('study.correctMoves')} className="field px-2 py-1 font-mono" data-testid="question-moves"/>
                                )}
                                <label className="flex items-center gap-2">{t('study.seconds')}
                                    <input type="number" min={10} max={600} value={question.seconds}
                                           onChange={(e) => setQuestion({...question, seconds: Number(e.target.value)})} className="field px-2 py-1 w-20"/>
                                </label>
                                <button type="button" onClick={ask} data-testid="question-ask" className={buttonClasses('primary', 'md', 'self-start')}>
                                    {t('study.ask')}
                                </button>
                            </section>
                        )}
                        {host && (
                            <section className="bg-black/30 rounded p-3 flex flex-col gap-2" data-testid="study-lesson">
                                <h3 className="font-bold text-amber-200">{t('study.lesson', {n: steps.length})}</h3>
                                <input value={note} onChange={(e) => setNote(e.target.value)} placeholder={t('study.note')} maxLength={300}
                                       className="field px-2 py-1" data-testid="lesson-note"/>
                                <div className="flex flex-wrap gap-2">
                                    <button type="button" onClick={() => setSteps((list) => [...list, lessonStep(board, note)])} data-testid="lesson-add"
                                            className={buttonClasses('secondary', 'sm')}>{t('study.addStep')}</button>
                                    <button type="button" disabled={!lessonReady} data-testid="lesson-download"
                                            onClick={() => downloadText(`regence-lesson-${code}.json`, JSON.stringify(lesson(), null, 1))}
                                            className={buttonClasses('secondary', 'sm')}>
                                        <Download size={13}/> {t('study.download')}
                                    </button>
                                    <button type="button" disabled={!lessonReady} data-testid="lesson-save"
                                            onClick={() => studyApi.saveMaterial(note || code, lesson()).then(() => setSteps([]))
                                                .catch((err) => setError(errorMessage(err, 'common.networkError')))}
                                            className={buttonClasses('primary', 'sm')}>{t('study.save')}</button>
                                </div>
                                {steps.length > 0 && !lessonReady && (
                                    <p className="text-xs text-amber-300" data-testid="lesson-hint">{t(hasQuestion ? 'study.lessonInvalid' : 'study.needQuestion')}</p>
                                )}
                            </section>
                        )}
                        {kidMode ? (
                            <p className="bg-black/30 rounded p-3 text-xs text-boxwood/70 italic" data-testid="study-chat-kid-mode">
                                {t('study.chatKidMode')}
                            </p>
                        ) : <section className="bg-black/30 rounded p-3 flex flex-col gap-2" data-testid="study-chat">
                            <div className="max-h-48 overflow-y-auto flex flex-col gap-0.5">
                                {room.chat.map((m, i) => (
                                    <p key={i}><span className="text-amber-300">{playerLabel(m.from, t)}:</span> {m.text}{' '}
                                        {!m.mine && m.from && <MessageReportButton target={m.from} text={m.text} studyCode={room.code}/>}
                                    </p>
                                ))}
                            </div>
                            <form className="flex gap-2" onSubmit={(e) => {
                                e.preventDefault();
                                if (message.trim()) void run(studyApi.chat(code, message)).then(() => setMessage(''));
                            }}>
                                <input value={message} onChange={(e) => setMessage(e.target.value)} maxLength={300} data-testid="chat-input"
                                       placeholder={t('study.chatPlaceholder')} className="field flex-1 px-2 py-1"/>
                                <button type="submit" aria-label={t('study.send')} className={buttonClasses('secondary', 'sm')}><Send size={14}/></button>
                            </form>
                        </section>}
                    </div>
                )}
            />
        </div>
    );
}
