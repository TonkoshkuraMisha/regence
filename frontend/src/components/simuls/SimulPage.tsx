// --- FILE: frontend/src/components/simuls/SimulPage.tsx ---
// One simultaneous exhibition (task 17.2), route /simuls/:id. While it is open: the players who joined, "Join" /
// "Leave" for a player, "Start" / "Cancel" for the host. Once started: the host's score and every board as a small
// diagram with the opponent, whose move (the host's boards to move first) and the result; a board opens on the
// main board (/correspondence/:id, task 48.36) with the simul's other boards live beside it; moves, draws and
// resignation are made there. While it runs the host may end it after a
// confirmation: the server draws every board still being played (task 45.17 B-6, owner decision of 13.12.2026). A player sees a link to their own board. The
// page asks the server again every POLL_MS while the simul is open or running. Data: services/simuls.ts.

import {useCallback, useEffect, useState} from 'react';
import {Link, useNavigate, useParams} from 'react-router-dom';
import {Users} from 'lucide-react';
import {playerLabel} from '../PlayerNameLink';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {confirmAction} from '../../services/confirm';
import {simulsApi} from '../../services/simuls';
import type {SimulBoard, SimulView} from '../../services/simuls';
import {MiniDiagram} from '../ui/MiniDiagram';
import {Badge, Button, Page, PageHeader, Section} from '../ui';

/** How often the page refreshes while players join or boards are played. */
const POLL_MS = 10_000;

export function SimulPage() {
    const {id} = useParams();
    const simulId = Number(id);
    const {t} = useI18n();
    const navigate = useNavigate();
    const [simul, setSimul] = useState<SimulView | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [busy, setBusy] = useState(false);

    const load = useCallback(async () => {
        try {
            setSimul(await simulsApi.get(simulId));
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    }, [simulId]);

    useEffect(() => {
        void load();
    }, [load]);

    const live = simul !== null && simul.status !== 'finished';
    useEffect(() => {
        if (!live) return;
        const timer = setInterval(() => void load(), POLL_MS);
        return () => clearInterval(timer);
    }, [live, load]);

    const act = async (action: () => Promise<SimulView>) => {
        setBusy(true);
        setError(null);
        try {
            setSimul(await action());
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        } finally {
            setBusy(false);
        }
    };

    const cancel = async () => {
        setBusy(true);
        try {
            await simulsApi.cancel(simulId);
            navigate('/simuls');
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
            setBusy(false);
        }
    };

    const finish = async () => {
        if (!(await confirmAction(t('simuls.finishConfirm')))) return;
        await act(() => simulsApi.finish(simulId));
    };

    if (!simul) {
        return (
            <Page width="narrow">
                {error ? <p role="alert" className="text-rose-300">{renderUiMessage(error, t)}</p> : <p>{t('simuls.loading')}</p>}
            </Page>
        );
    }

    const boardCell = (board: SimulBoard) => {
        const hostToMove = board.status === 'active' && board.turn === simul.host_color;
        return (
            <li key={board.game_id}>
                <Link to={`/correspondence/${board.game_id}`} data-testid={`simul-board-${board.game_id}`}
                      className="flex flex-col items-center gap-1 p-2 rounded-md bg-black/25 hover:bg-black/40 border border-amber-900/40 transition">
                    <MiniDiagram fen={board.fen} size={128}/>
                    <span className="text-sm font-semibold text-amber-200 wrap-anywhere max-w-full">{board.opponent ?? '?'}</span>
                    {board.status === 'finished'
                        ? <Badge>{board.result}</Badge>
                        : <Badge tone={hostToMove ? 'accent' : 'neutral'}>
                            {t(hostToMove ? 'simuls.hostToMove' : 'simuls.playerToMove')}
                        </Badge>}
                </Link>
            </li>
        );
    };

    return (
        <Page width="default" testId="simul-page">
            <PageHeader icon={<Users size={22}/>} title={t('simuls.cardTitle', {host: simul.host ?? '?'})}
                        description={t('simuls.cardLine', {players: simul.players, boards: simul.max_boards})}
                        actions={<Link to="/simuls" className="text-amber-300 hover:text-amber-200 text-sm">{t('simuls.back')}</Link>}/>
            <p role="status" data-testid="simul-status" className="font-bold text-amber-300 mb-3">
                {t(`simuls.status.${simul.status}`)}
                {simul.status !== 'open' && ` · ${t('simuls.score', {score: simul.score, finished: simul.finished_boards,
                    boards: simul.boards.length})}`}
            </p>
            {error && <p role="alert" className="text-rose-300 text-sm mb-3">{renderUiMessage(error, t)}</p>}
            {simul.status === 'running' && simul.is_host && (
                <Button disabled={busy} data-testid="simul-finish" className="mb-3" onClick={() => void finish()}>
                    {t('simuls.finish')}
                </Button>
            )}

            {simul.status === 'open' && (
                <Section title={t('simuls.entrants')}>
                    {simul.entrants.length
                        ? <ul className="flex flex-wrap gap-2 mb-3" data-testid="simul-entrants">
                            {simul.entrants.map((name, index) => <li key={name ?? `hidden-${index}`}><Badge>{playerLabel(name, t)}</Badge></li>)}
                        </ul>
                        : <p className="text-boxwood/80 mb-3">{t('simuls.noEntrants')}</p>}
                    <div className="flex flex-wrap gap-2">
                        {simul.is_host ? (
                            <>
                                <Button variant="primary" disabled={busy || simul.players === 0} data-testid="simul-start"
                                        onClick={() => void act(() => simulsApi.start(simul.id))}>
                                    {t('simuls.start')}
                                </Button>
                                <Button disabled={busy} data-testid="simul-cancel" onClick={() => void cancel()}>
                                    {t('simuls.cancel')}
                                </Button>
                            </>
                        ) : simul.joined ? (
                            <Button disabled={busy} data-testid="simul-leave" onClick={() => void act(() => simulsApi.leave(simul.id))}>
                                {t('simuls.leave')}
                            </Button>
                        ) : (
                            <Button variant="primary" disabled={busy || simul.players >= simul.max_boards} data-testid="simul-join"
                                    onClick={() => void act(() => simulsApi.join(simul.id))}>
                                {t('simuls.join')}
                            </Button>
                        )}
                    </div>
                </Section>
            )}

            {simul.my_game_id !== null && (
                <Link to={`/correspondence/${simul.my_game_id}`} data-testid="simul-my-board"
                      className="inline-block mb-3 text-amber-300 hover:text-amber-200 font-semibold">
                    {t('simuls.myBoard')}
                </Link>
            )}

            {simul.boards.length > 0 && (
                <Section title={t('simuls.boardsTitle')}>
                    <ul className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">{simul.boards.map(boardCell)}</ul>
                </Section>
            )}
        </Page>
    );
}
