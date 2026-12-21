// --- FILE: frontend/src/components/correspondence/CorrespondenceGamePage.tsx ---
// One correspondence game (task 17.2), route /correspondence/:id: the board (PuzzleBoard, the move is checked by the
// server against the line the page shows), the moves, whose move and until when, a draw offer and its answer,
// resignation, and at the end the result with a link to the game in the archive (its review). While it is the
// opponent's move the page asks the server again every POLL_MS; a notification also says when the opponent has moved.
// A sent move stays on the board while the server answers (the piece does not jump back to its square); a refusal
// returns the server position.
// A simul board (task 17.2, services/simuls.ts) opens here too: no deadline, and the way back leads to the simul.
// A failed load or poll shows "could not load" with "Try again" (LoadFailed) until the next answer arrives (task 39.71:
// one failed poll used to stay on the page for good, and a failed first load had no way to try again); a refused move
// or answer keeps its own text.
// Data: services/correspondence.ts.

import {useCallback, useEffect, useState} from 'react';
import {Link, useParams} from 'react-router-dom';
import {Flag, Handshake, Mail} from 'lucide-react';
import {hasMessage, renderUiMessage, useI18n} from '../../i18n';
import type {MessageKey, UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {correspondenceApi} from '../../services/correspondence';
import type {CorrespondenceGame} from '../../services/correspondence';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {fenAfterUci, sanMoves} from '../puzzles/puzzleNotation';
import {Button, Page, PageHeader} from '../ui';
import {LoadFailed, loadFailure} from '../ui/LoadFailed';
import {everyWhileVisible} from '../../hooks/useTick';
import {confirmAction} from '../../services/confirm';
import {uciSquares} from '../../services/uci';

/** How often the page asks for the opponent's move while waiting. */
const POLL_MS = 15_000;
const START_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';

export function CorrespondenceGamePage() {
    const {id} = useParams();
    const gameId = Number(id);
    const {t, date} = useI18n();
    const [game, setGame] = useState<CorrespondenceGame | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [loadError, setLoadError] = useState<UiMessage | null>(null);
    const [busy, setBusy] = useState(false);
    // The move sent and not yet answered: the board shows it at once.
    const [sentMove, setSentMove] = useState<{ uci: string; fen: string } | null>(null);

    const load = useCallback(async () => {
        try {
            setGame(await correspondenceApi.game(gameId));
            setLoadError(null);
        } catch (err) {
            setLoadError(loadFailure(err));
        }
    }, [gameId]);

    useEffect(() => {
        void load();
    }, [load]);

    const waiting = Boolean(game && game.status === 'active' && !game.my_turn);
    useEffect(() => {
        if (!waiting) return;
        return everyWhileVisible(() => void load(), POLL_MS);   // paused in a hidden tab (task 48.18)
    }, [waiting, load]);

    const act = async (action: () => Promise<CorrespondenceGame>) => {
        setBusy(true);
        setError(null);
        try {
            setGame(await action());
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
            void load();
        } finally {
            setBusy(false);
            setSentMove(null);
        }
    };

    if (!game) {
        return (
            <Page width="narrow">
                {loadError ? <LoadFailed error={loadError} onRetry={() => void load()} testId="corr-load-failed"/>
                    : <p>{t('correspondence.loading')}</p>}
            </Page>
        );
    }

    const last = sentMove?.uci ?? game.moves[game.moves.length - 1];
    const sendMove = (uci: string) => {
        const fen = fenAfterUci(game.fen, uci);
        if (fen) setSentMove({uci, fen});
        void act(() => correspondenceApi.move(game.id, uci, game.moves.length));
    };
    const sans = sanMoves(START_FEN, game.moves);
    const reasonKey = `status.reasons.${game.termination}` as MessageKey;
    const offeredByMe = game.draw_offer !== null && game.draw_offer === game.my_color;
    const offeredToMe = game.draw_offer !== null && game.my_color !== null && game.draw_offer !== game.my_color;

    return (
        <Page width="default" testId="correspondence-game">
            <PageHeader icon={<Mail size={22}/>}
                        title={t('correspondence.gameTitle', {white: game.white.username ?? '?', black: game.black.username ?? '?'})}
                        description={game.days_per_move === null ? t('simuls.boardOf')
                            : t('correspondence.daysOption', {days: game.days_per_move})}
                        actions={game.simul_id
                            ? <Link to={`/simuls/${game.simul_id}`} className="text-amber-300 hover:text-amber-200 text-sm">{t('simuls.back')}</Link>
                            : <Link to="/correspondence" className="text-amber-300 hover:text-amber-200 text-sm">{t('correspondence.back')}</Link>}/>
            <div className="flex flex-col lg:flex-row gap-4">
                <div className="w-full lg:w-[min(70vh,600px)] shrink-0">
                    <PuzzleBoard fen={sentMove?.fen ?? game.fen} orientation={game.my_color ?? 'white'}
                                 interactive={game.my_turn && !busy}
                                 lastMove={last ? uciSquares(last) : null}
                                 onMove={sendMove}/>
                </div>
                <aside className="flex-1 min-w-0 flex flex-col gap-3 text-sm">
                    <p role="status" data-testid="corr-status" className="font-bold text-amber-300">
                        {game.status === 'finished'
                            ? t('correspondence.result', {
                                result: game.result ?? '*',
                                reason: game.termination && hasMessage(reasonKey) ? t(reasonKey) : '',
                            })
                            : game.my_color === null
                                ? t('correspondence.spectator')
                                : t(game.my_turn ? 'correspondence.yourTurn' : 'correspondence.theirTurn')}
                    </p>
                    {game.status === 'active' && game.turn_deadline && (
                        <p className="text-boxwood/80">
                            {t('correspondence.deadline', {time: date(game.turn_deadline, 'dayTime')})}
                        </p>
                    )}
                    {offeredByMe && <p className="text-sky-300">{t('correspondence.drawOffered')}</p>}
                    {offeredToMe && game.status === 'active' && (
                        <div className="flex flex-wrap items-center gap-2" data-testid="corr-draw-offer">
                            <span className="text-sky-300">{t('correspondence.drawOfferedToYou')}</span>
                            <Button size="sm" variant="primary" disabled={busy}
                                    onClick={() => void act(() => correspondenceApi.draw(game.id))}>
                                {t('correspondence.acceptDraw')}
                            </Button>
                            <Button size="sm" disabled={busy} onClick={() => void act(() => correspondenceApi.declineDraw(game.id))}>
                                {t('correspondence.declineDraw')}
                            </Button>
                        </div>
                    )}
                    {game.status === 'active' && game.my_color !== null && (
                        <div className="flex flex-wrap gap-2">
                            {!game.draw_offer && (
                                <Button size="sm" icon={<Handshake size={14}/>} disabled={busy} data-testid="corr-offer-draw"
                                        onClick={() => void act(() => correspondenceApi.draw(game.id))}>
                                    {t('correspondence.offerDraw')}
                                </Button>
                            )}
                            <Button size="sm" variant="danger" icon={<Flag size={14}/>} disabled={busy} data-testid="corr-resign"
                                    onClick={() => void confirmAction(t('controls.resignConfirm')).then((yes) => yes && act(() => correspondenceApi.resign(game.id)))}>
                                {t('correspondence.resign')}
                            </Button>
                        </div>
                    )}
                    {game.game_id !== null && (
                        <Link to={`/game/${game.game_id}`} className="text-amber-300 hover:text-amber-200" data-testid="corr-archive">
                            {t('correspondence.toArchive')}
                        </Link>
                    )}
                    {error && <p role="alert" className="text-rose-300">{renderUiMessage(error, t)}</p>}
                    {loadError && <LoadFailed error={loadError} onRetry={() => void load()} testId="corr-load-failed"/>}
                    <section>
                        <h2 className="font-bold text-amber-400 mb-1">{t('correspondence.moves')}</h2>
                        <ol className="grid grid-cols-[auto_1fr_1fr] gap-x-3 gap-y-0.5 font-mono" data-testid="corr-moves">
                            {sans.filter((_, i) => i % 2 === 0).map((white, i) => (
                                <li key={i} className="contents">
                                    <span className="text-boxwood/60">{i + 1}.</span>
                                    <span>{white}</span>
                                    <span>{sans[i * 2 + 1] ?? ''}</span>
                                </li>
                            ))}
                        </ol>
                    </section>
                </aside>
            </div>
        </Page>
    );
}
