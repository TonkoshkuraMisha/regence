// --- FILE: frontend/src/components/arena/ArenaPodium.tsx ---
// The finished arena's podium and summary (task 33.7, owner decision of 02.12; ideas only, our own trophies from
// tournaments/Trophy.tsx): for every visitor of a finished arena, three trophies - the winner in the middle and higher -
// with each prize winner's performance, games, win share and berserk share, and the tournament's numbers beside them
// (players, average rating, games, moves, white and black wins, draws, berserks). Text never sits under confetti or
// pictures, so the names and numbers stay readable. All numbers come from the server (GET /arenas/{id}: standings with
// berserks, summary - src/services/arena_results.py); the shares of a player are computed here from their own counts.

import {useI18n} from '../../i18n';
import type {ArenaStanding, ArenaSummary} from '../../services/arenas';
import {Trophy} from '../tournaments/Trophy';

// The order on the stand: second on the left, the winner in the middle, third on the right.
const STAND_ORDER = [2, 1, 3] as const;
// How far each place's column is lowered, so the winner stands highest.
const STEP_CLASS: Record<1 | 2 | 3, string> = {1: 'mt-0', 2: 'mt-6', 3: 'mt-10'};
const TROPHY_CLASS: Record<1 | 2 | 3, string> = {1: 'w-20 sm:w-32 h-auto', 2: 'w-16 sm:w-28 h-auto', 3: 'w-14 sm:w-24 h-auto'};

/** A whole percent of part in whole; no games - a dash. */
function share(part: number, whole: number): string {
    return whole > 0 ? `${Math.round((100 * part) / whole)}%` : '—';
}

function Line({label, value}: { label: string; value: string | number }) {
    return (
        <div className="flex justify-between gap-2 min-w-0">
            <dt className="text-boxwood/75 truncate">{label}</dt>
            <dd className="font-mono font-bold text-amber-100">{value}</dd>
        </div>
    );
}

export function ArenaPodium({standings, summary}: { standings: ArenaStanding[]; summary: ArenaSummary }) {
    const {t} = useI18n();
    const played = standings.filter((s) => s.games > 0);
    const dash = (value: number | null) => (value === null ? '—' : `${value}%`);
    return (
        <section className="bg-acacia p-3 rounded-lg border-2 border-acacia-dark grid gap-4 lg:grid-cols-[minmax(0,1fr)_16rem] min-w-0"
                 data-testid="arena-podium">
            <div className="flex justify-center items-start gap-2 sm:gap-6 min-w-0">
                {STAND_ORDER.map((place) => {
                    const row = played[place - 1];
                    if (!row) return null;
                    return (
                        <div key={place} className={`flex flex-col items-center gap-1 min-w-0 flex-1 sm:flex-none max-w-[10rem] ${STEP_CLASS[place]}`}
                             data-testid={`arena-podium-${place}`}>
                            <Trophy place={place} className={TROPHY_CLASS[place]} testId={`arena-trophy-${place}`}/>
                            <span className="font-bold text-amber-200 truncate max-w-full">{row.username}</span>
                            <dl className="text-xs flex flex-col gap-0.5 w-full sm:w-36">
                                <Line label={t('arenas.performance')} value={row.performance ?? '—'}/>
                                <Line label={t('arenas.games')} value={row.games}/>
                                <Line label={t('arenas.podium.wins')} value={share(row.wins, row.games)}/>
                                <Line label={t('arenas.podium.berserk')} value={share(row.berserks ?? 0, row.games)}/>
                            </dl>
                        </div>
                    );
                })}
            </div>
            <div className="text-sm min-w-0" data-testid="arena-summary">
                <h2 className="font-bold text-amber-200 mb-2">{t('arenas.summary.title')}</h2>
                <dl className="flex flex-col gap-1">
                    <Line label={t('arenas.summary.players')} value={summary.players}/>
                    <Line label={t('arenas.summary.averageRating')} value={summary.average_rating ?? '—'}/>
                    <Line label={t('arenas.summary.games')} value={summary.games}/>
                    <Line label={t('arenas.summary.moves')} value={summary.moves}/>
                    <Line label={t('arenas.summary.whiteWins')} value={dash(summary.white_wins)}/>
                    <Line label={t('arenas.summary.blackWins')} value={dash(summary.black_wins)}/>
                    <Line label={t('arenas.summary.draws')} value={dash(summary.draws)}/>
                    <Line label={t('arenas.summary.berserk')} value={dash(summary.berserk_rate)}/>
                </dl>
            </div>
        </section>
    );
}

/** The score line of a standings row: the points of each game in turn; a doubled ("fire") game stands out. */
export function ScoreLine({sheet}: { sheet: number[] }) {
    return (
        <span className="font-mono inline-flex gap-[3px] justify-end" data-testid="arena-score-line">
            {sheet.map((points, i) => (
                <span key={i} className={points >= 4 ? 'text-orange-400 font-bold' : 'text-boxwood/80'}>{points}</span>
            ))}
        </span>
    );
}
