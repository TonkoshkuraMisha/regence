// The puzzle books (task 48.45, owner request of 30.12.2026): the positions of a printed chess course, sorted into books by
// theme. /puzzles/books lists the books in order, each a card with its description and the player's progress (solved of
// total); /puzzles/books/:code solves a book in order on the main board, starting at the first unsolved puzzle, with steps
// back and forward. Puzzles are checked by the server (/puzzles/{id}/move) and do not change the puzzle rating.
// Data: services/puzzles.ts (puzzlesApi.books is GET /puzzles/books, bookTask is /puzzles/books/{code}/{index}); the
// server is src/services/puzzle_books.py. Book names and descriptions are puzzleBooks.books.<code>.*; the task line is
// puzzleBooks.task.<goal>.<colour> by the goal and colour the server sends. Signed-in players only (the routes need a token).

import {useCallback, useEffect, useState} from 'react';
import {Link, useParams} from 'react-router-dom';
import {ArrowLeft, ArrowRight, Check} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {MessageKey, UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {puzzlesApi} from '../../services/puzzles';
import type {BookTask, PuzzleBook} from '../../services/puzzles';
import {CoursePuzzle} from '../learn/MateCourse';
import {GuestNotice} from '../GuestNotice';
import {buttonClasses} from '../ui/Button';
import {Badge, Card, CardGrid, Glyph, Page, PageHeader, ProgressBar} from '../ui';

/** The task line of a book puzzle by its goal and the solver's colour (an unknown goal reads as "find the best move"). */
export function bookTaskKey(goal: string | null, color: 'white' | 'black'): MessageKey {
    const known = goal === 'mate' || goal === 'draw' || goal === 'promotion' ? goal : 'material';
    return `puzzleBooks.task.${known}.${color}` as MessageKey;
}

function BackLink({to, label}: { to: string; label: string }) {
    return <Link to={to} className="text-sm text-amber-400 hover:underline flex items-center gap-1"><ArrowLeft size={14}/> {label}</Link>;
}

function BookCard({book}: { book: PuzzleBook }) {
    const {t} = useI18n();
    const name = t(`puzzleBooks.books.${book.code}.name` as MessageKey);
    const description = t(`puzzleBooks.books.${book.code}.short` as MessageKey);
    if (book.total === 0) {
        return <Card variant="muted" testId={`book-${book.code}`} title={name} description={description}
                     badge={<Badge>{t('mateCourse.soon')}</Badge>}/>;
    }
    const done = book.next === null;
    return (
        <Card testId={`book-${book.code}`} title={name} description={description} to={`/puzzles/books/${book.code}`}
              badge={done ? <Badge tone="success" icon={<Check size={12}/>}>{t('learn.completed')}</Badge> : undefined}
              footer={<span className="text-sm text-amber-300">{t(done ? 'learn.review' : book.solved ? 'puzzleBooks.continue' : 'learn.start')}</span>}>
            <ProgressBar value={book.solved} max={book.total} label={name} showNumbers/>
        </Card>
    );
}

export function PuzzleBooksPage() {
    const {t} = useI18n();
    const [books, setBooks] = useState<PuzzleBook[] | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const loggedIn = Boolean(getToken());
    useEffect(() => {
        if (!loggedIn) return;
        puzzlesApi.books().then((r) => setBooks(r.books)).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, [loggedIn]);
    return (
        <Page testId="books-page">
            <BackLink to="/puzzles" label={t('nav.groups.puzzles')}/>
            <PageHeader title={t('puzzleBooks.title')} icon={<Glyph name="books" size={28}/>} description={t('puzzleBooks.intro')}/>
            {!loggedIn && <GuestNotice text="puzzleBooks.loginRequired" testId="books-login"/>}
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            {books && <CardGrid>{books.map((book) => <BookCard key={book.code} book={book}/>)}</CardGrid>}
        </Page>
    );
}

export function PuzzleBookPage() {
    const {t} = useI18n();
    const {code = ''} = useParams<{ code: string }>();
    const [task, setTask] = useState<BookTask | null>(null);
    const [solved, setSolved] = useState<number | null>(null);
    const [outcome, setOutcome] = useState<boolean | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const loggedIn = Boolean(getToken());

    const open = useCallback((index: number) => {
        setError(null);
        // The previous puzzle stays on the board until the next one arrives, so the page does not jump.
        puzzlesApi.bookTask(code, index).then((next) => {
            setTask(next);
            setOutcome(null);
        }).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, [code]);

    useEffect(() => {
        if (!loggedIn) return;
        puzzlesApi.books().then((r) => {
            const book = r.books.find((b) => b.code === code);
            if (!book || book.total === 0) {
                setError({key: 'serverErrors.no_puzzles_available'});
                return;
            }
            setSolved(book.solved);
            open(book.next ?? 0);
        }).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, [code, loggedIn, open]);

    const done = (ok: boolean) => {
        setOutcome(ok);
        if (ok && task && !task.solved_before) setSolved((count) => (count ?? 0) + 1);
    };

    const name = t(`puzzleBooks.books.${code}.name` as MessageKey);
    if (!loggedIn || !task) {
        return (
            <Page testId="book-page">
                <BackLink to="/puzzles/books" label={t('puzzleBooks.title')}/>
                <PageHeader title={name}/>
                {!loggedIn && <GuestNotice text="puzzleBooks.loginRequired" testId="books-login"/>}
                {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            </Page>
        );
    }
    const last = task.index === task.total - 1;
    return (
        <div className="contents" data-testid="book-page">
            <CoursePuzzle key={task.id} puzzle={task} onDone={done} task={t(bookTaskKey(task.goal, task.color))}
                          solvedText={t('puzzleBooks.solved')} column={(
                <div className="flex flex-col gap-3 text-boxwood-light">
                    <BackLink to="/puzzles/books" label={t('puzzleBooks.title')}/>
                    <h1 className="text-2xl font-bold text-amber-200">{name}</h1>
                    <p className="text-sm text-boxwood/80" data-testid="book-task-of">
                        {t('mateCourse.taskOf', {index: task.index + 1, total: task.total})}
                        {solved !== null && <> · {t('puzzleBooks.solvedOf', {solved, total: task.total})}</>}
                    </p>
                    {task.solved_before && <Badge tone="success" icon={<Check size={12}/>}>{t('puzzleBooks.solvedBefore')}</Badge>}
                </div>
            )}>
                <div className="flex flex-wrap gap-2">
                    {task.index > 0 && (
                        <button type="button" onClick={() => open(task.index - 1)} data-testid="book-prev"
                                className={buttonClasses('secondary', 'md', 'flex gap-2')}>
                            <ArrowLeft size={16}/> {t('puzzleBooks.previous')}
                        </button>
                    )}
                    {!last && (
                        <button type="button" onClick={() => open(task.index + 1)} data-testid="book-next"
                                className={buttonClasses(outcome === null ? 'secondary' : 'primary', 'md', 'flex gap-2')}>
                            {t(outcome === null ? 'puzzleBooks.skip' : 'mateCourse.nextTask')} <ArrowRight size={16}/>
                        </button>
                    )}
                    {last && outcome !== null && (
                        <Link to="/puzzles/books" data-testid="book-finished" className={buttonClasses('primary', 'md')}>
                            {t('puzzleBooks.backToBooks')}
                        </Link>
                    )}
                </div>
                {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            </CoursePuzzle>
        </div>
    );
}
