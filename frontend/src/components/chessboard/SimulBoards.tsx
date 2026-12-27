// --- FILE: frontend/src/components/chessboard/SimulBoards.tsx ---
// A simul's other boards beside the main board (owner request of 26.12.2026, task 48.36): while the player's board of a
// simul is on the main board, every board of the simul shows here as a small live diagram with the opponent and whose
// move it is (the board on screen marked); a click puts that board on the main board. The host gets "next board where
// it is my move". The list is read every SIMUL_BOARDS_POLL_MS while the simul runs (paused in a hidden tab), and when it
// shows the board on screen in a newer position, onCurrentMoved asks the main board to read its game at once. An answer
// newer than the one shown is shown even if a later read was asked meanwhile, an older one is dropped, and until a first
// answer arrives the list is read again on the same beat (cold audit 27.12, task 39.200: requiring the latest read froze
// the list behind a slow server, and a failed first read left the panel away for good). Data: GET /simuls/{id}
// (services/simuls.ts).

import {useCallback, useEffect, useRef, useState} from 'react';
import {Link, useNavigate} from 'react-router-dom';
import {useI18n} from '../../i18n';
import {simulsApi} from '../../services/simuls';
import type {SimulView} from '../../services/simuls';
import {everyWhileVisible} from '../../hooks/useTick';
import {MiniDiagram} from '../ui/MiniDiagram';
import {Badge, Button} from '../ui';
import {SIMUL_BOARDS_POLL_MS, currentBoardMoved, nextHostBoard} from './simulBoardRules';

/** The size of a board's diagram in the column, px. */
const DIAGRAM_PX = 96;

interface SimulBoardsProps {
    simulId: number;
    /** The game on the main board. */
    currentGameId: number;
    /** The position the main board shows (its FEN), to see that the list has a newer one. */
    shownFen: string | null;
    onCurrentMoved: () => void;
}

export function SimulBoards({simulId, currentGameId, shownFen, onCurrentMoved}: SimulBoardsProps) {
    const {t} = useI18n();
    const navigate = useNavigate();
    const [simul, setSimul] = useState<SimulView | null>(null);
    // Reads are numbered: `shown` - the read whose answer is on screen, `since` - the first read of this simul.
    const asked = useRef(0);
    const shown = useRef(0);
    const since = useRef(0);

    const load = useCallback(() => {
        const ticket = ++asked.current;
        simulsApi.get(simulId).then((next) => {
            if (ticket <= shown.current || ticket < since.current) return;
            shown.current = ticket;
            setSimul(next);
        }, () => undefined);   // a missed read leaves the last list; the next tick reads again
    }, [simulId]);

    useEffect(() => {
        since.current = asked.current + 1;
        load();
    }, [load]);

    // Read on the beat while the simul runs, and until a first answer came.
    const polling = simul === null || simul.status === 'running';
    const running = simul?.status === 'running';
    useEffect(() => {
        if (!polling) return;
        return everyWhileVisible(load, SIMUL_BOARDS_POLL_MS);
    }, [polling, load]);

    const moved = simul !== null && currentBoardMoved(simul.boards, currentGameId, shownFen);
    useEffect(() => {
        if (moved) onCurrentMoved();
    }, [moved, onCurrentMoved]);

    if (!simul || simul.boards.length === 0) return null;
    const next = simul.is_host ? nextHostBoard(simul.boards, currentGameId, simul.host_color) : null;
    return (
        <section className="flex flex-col gap-2 min-h-0" data-testid="simul-boards">
            <div className="flex items-center justify-between gap-2">
                <h2 className="font-bold text-amber-400 text-sm">{t('simuls.boardsTitle')}</h2>
                <span className="text-xs text-boxwood/80">
                    {t('simuls.score', {score: simul.score, finished: simul.finished_boards, boards: simul.boards.length})}
                </span>
            </div>
            {simul.is_host && running && (
                <Button size="sm" variant="primary" disabled={next === null} data-testid="simul-next-board"
                        onClick={() => next !== null && navigate(`/correspondence/${next}`)}>
                    {t('simuls.nextBoard')}
                </Button>
            )}
            <ul className="grid grid-cols-3 gap-2">
                {simul.boards.map((board) => {
                    const current = board.game_id === currentGameId;
                    const hostToMove = board.status === 'active' && board.turn === simul.host_color;
                    return (
                        <li key={board.game_id}>
                            <Link to={`/correspondence/${board.game_id}`} data-testid={`simul-side-board-${board.game_id}`}
                                  aria-current={current ? 'true' : undefined}
                                  className={`flex flex-col items-center gap-1 p-1 rounded-md border transition ${current
                                      ? 'bg-amber-900/40 border-amber-400' : 'bg-black/25 hover:bg-black/40 border-amber-900/40'}`}>
                                <MiniDiagram fen={board.fen} size={DIAGRAM_PX} orientation={simul.host_color}/>
                                <span className="text-xs font-semibold text-amber-200 wrap-anywhere max-w-full">{board.opponent ?? '?'}</span>
                                {board.status === 'finished'
                                    ? <Badge>{board.result}</Badge>
                                    : <Badge tone={hostToMove ? 'accent' : 'neutral'}>
                                        {t(hostToMove ? 'simuls.hostToMove' : 'simuls.playerToMove')}
                                    </Badge>}
                            </Link>
                        </li>
                    );
                })}
            </ul>
        </section>
    );
}
