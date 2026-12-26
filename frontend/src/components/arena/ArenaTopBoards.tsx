// --- FILE: frontend/src/components/arena/ArenaTopBoards.tsx ---
// The arena's top boards live (task 48.34, owner request 26.12.2026): beside the table, under the tournament chat, small
// boards of the leaders' games in progress - the position with its last move, both players with their arena score and
// their clocks. The list comes from GET /arenas/{id}/boards (src/services/arena_live.py: the leaders' games first, only
// those this viewer may watch), polled every BOARDS_POLL_MS while the page is visible; between two polls the clock of the
// side to move counts down from the moment the answer came. The WebSocket watches one game per player, so the small
// boards are read over HTTP and a click opens the game on the main board, where it is watched live (the Watch page does
// the same). Nothing is shown while no game of the arena is in progress, nor after the arena is over.
import {useCallback, useEffect, useRef, useState} from 'react';
import {useNavigate} from 'react-router-dom';
import {useI18n} from '../../i18n';
import {useTick} from '../../hooks/useTick';
import {arenasApi} from '../../services/arenas';
import type {ArenaBoard, ArenaBoardSide} from '../../services/arenas';
import {quietFailure} from '../../services/failures';
import {formatTime} from '../chessboard/hooks/useClock';
import {BotMark} from '../PlayerMarks';
import {MiniDiagram} from '../ui/MiniDiagram';

/** How often the boards are read again, ms: a move shows within this time (the arena page itself polls every 5 s). */
export const BOARDS_POLL_MS = 3000;
/** How often the running clock is redrawn between two reads, ms. */
const CLOCK_TICK_MS = 1000;
/** The side of a small board, CSS px: three of them fit beside the table on a wide screen. */
const BOARD_PX = 132;

interface ArenaTopBoardsProps {
    arenaId: number;
    /** Whether the arena is running: an arena not started or over has no games in progress to read. */
    live: boolean;
}

/** The leaders' games of a running arena as small live boards; nothing while there is none. */
export function ArenaTopBoards({arenaId, live}: ArenaTopBoardsProps) {
    const {t} = useI18n();
    const navigate = useNavigate();
    const [boards, setBoards] = useState<ArenaBoard[]>([]);
    // When the latest answer came (Date.now): the clock of the side to move runs from it.
    const readAt = useRef(0);
    const [now, setNow] = useState(0);

    const load = useCallback(() => {
        arenasApi.boards(arenaId).then((answer) => {
            readAt.current = Date.now();
            setNow(readAt.current);
            setBoards(answer.boards);
        }).catch(quietFailure('arena top boards'));
    }, [arenaId]);
    useEffect(() => {
        if (live) load();
        else setBoards([]);
    }, [live, load]);
    useTick(load, BOARDS_POLL_MS, live);
    useTick(() => setNow(Date.now()), CLOCK_TICK_MS, live && boards.length > 0);

    if (!live || boards.length === 0) return null;
    const elapsed = Math.max(0, now - readAt.current);
    return (
        <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70" data-testid="arena-top-boards">
            <h2 className="font-bold text-amber-200 mb-2">{t('arenas.topBoards')}</h2>
            <div className="flex flex-wrap gap-3 justify-center">
                {boards.map((board) => {
                    const last = board.last_move;
                    const highlights = last ? [last.slice(0, 2), last.slice(2, 4)] : [];
                    const label = t('arenas.watchBoard', {white: board.white.username, black: board.black.username});
                    return (
                        <button key={board.game_id} type="button" aria-label={label} title={label}
                            onClick={() => navigate('/', {state: {spectate: board.game_id}})}
                            className="flex flex-col gap-1 rounded-md p-1 hover:bg-acacia-light/40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-amber-400"
                            data-testid="arena-top-board" data-game-id={board.game_id}>
                            <BoardSide side={board.black} running={board.turn === 'black'} elapsed={elapsed} t={t}/>
                            <MiniDiagram fen={board.fen} size={BOARD_PX} highlights={highlights}/>
                            <BoardSide side={board.white} running={board.turn === 'white'} elapsed={elapsed} t={t}/>
                        </button>
                    );
                })}
            </div>
        </section>
    );
}

interface BoardSideProps {
    side: ArenaBoardSide;
    /** Whether this side is to move: its clock runs. */
    running: boolean;
    /** Milliseconds since the board was read. */
    elapsed: number;
    t: ReturnType<typeof useI18n>['t'];
}

/** A player's line above or below a small board: name, bot mark, arena score and clock. */
function BoardSide({side, running, elapsed, t}: BoardSideProps) {
    const left = Math.max(0, side.time_ms - (running ? elapsed : 0));
    return (
        <span className="flex items-center justify-between gap-2 text-xs w-full" style={{maxWidth: BOARD_PX}}>
            {/* A long name is cut, never the score after it. */}
            <span className="flex items-center gap-1 min-w-0 text-boxwood">
                <span className="truncate">{side.username}</span>
                {side.bot && <BotMark size={12} label={t('common.botMark')}/>}
                <span className="text-boxwood/60 shrink-0">{side.score}</span>
            </span>
            <span className={`tabular-nums ${running ? 'text-amber-200 font-semibold' : 'text-boxwood/70'}`}
                data-testid="arena-top-board-clock">{formatTime(left)}</span>
        </span>
    );
}
