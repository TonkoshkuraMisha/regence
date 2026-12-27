// --- FILE: frontend/src/components/arena/ConferenceMatches.tsx ---
// Conference matches (task 33.6, the owner's scheme 18.11): once a week two conferences play a match: boards by rating,
// on a board a game with White and a game with Black, a win is 1, a draw is 1/2. Rules and the score are computed by the server
// (src/services/conference_match_rules.py, arena.match_view, conferences.matches); here only display:
// MatchBoards is the score and boards on the match page (/arenas/:id), MatchList is the season's matches and the nearest ones on /conferences.
// The players of the boards carry the status dot (PresenceDot, task 44.1), mirrored: before the home name, after the guest's.

import {Link} from 'react-router-dom';
import {Swords} from 'lucide-react';
import {playerLabel} from '../PlayerNameLink';
import {NameWithStatus} from '../PresenceDot';
import {useI18n} from '../../i18n';
import {conferenceKey} from '../../services/arenas';
import type {MatchDetail} from '../../services/arenas';
import type {MatchRow} from '../../services/conferences';
import {EmptyState, Section} from '../ui';

// Type of the translation function t from useI18n, for helper functions outside components.
type T = ReturnType<typeof useI18n>['t'];

/** Conference name in the player's language; an unknown key is shown as is. */
export function conferenceName(value: string | null | undefined, t: T): string {
    const key = conferenceKey(value);
    return key ? t(`arenas.conferences.${key}`) : value ?? '';
}

/** Score "1½" instead of "1.5": this is the accepted way to write match points. */
export function matchScore(value: number): string {
    const whole = Math.floor(value);
    const half = value - whole >= 0.5 ? '½' : '';
    return whole === 0 && half ? half : `${whole}${half}`;
}

/** Match score and boards (a game with White and with Black on each) on the match page /arenas/:id; without boards, a hint. */
export function MatchBoards({match}: { match: MatchDetail }) {
    const {t} = useI18n();
    return (
        <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70 overflow-x-auto flex flex-col gap-2" data-testid="match-boards">
            <div className="flex flex-wrap items-center justify-center gap-3 text-lg font-bold text-amber-200" data-testid="match-score">
                <span>{conferenceName(match.home, t)}</span>
                <span className="font-mono text-2xl">{matchScore(match.home_score)} : {matchScore(match.guest_score)}</span>
                <span>{conferenceName(match.guest, t)}</span>
            </div>
            <p className="text-sm text-boxwood/75 text-center">
                {t('arenas.match.entries', {home: match.home_players, guest: match.guest_players})}
                {match.entry_open ? '' : ` · ${t('arenas.match.lineupSet')}`}
            </p>
            {match.boards.length === 0 ? (
                <p className="text-sm text-boxwood/70">{t('arenas.match.noBoards')}</p>
            ) : (
                <table className="data-table w-full text-sm">
                    <thead>
                        <tr className="text-boxwood/70 text-left">
                            <th>{t('arenas.match.board')}</th>
                            <th>{conferenceName(match.home, t)}</th>
                            <th className="text-center">{t('arenas.score')}</th>
                            <th className="text-right">{conferenceName(match.guest, t)}</th>
                        </tr>
                    </thead>
                    <tbody>
                        {match.boards.map((row) => (
                            <tr key={row.board} data-testid={`match-board-${row.board}`}>
                                <td>{row.board}</td>
                                <td className="break-all">
                                    <NameWithStatus username={row.home.hidden ? null : row.home.username}>
                                        {playerLabel(row.home.username, t)}
                                    </NameWithStatus>
                                    {' '}<span className="text-xs text-boxwood/60">{row.home.rating}</span>
                                </td>
                                <td className="text-center font-mono font-bold">{matchScore(row.home.score)} : {matchScore(row.guest.score)}</td>
                                <td className="text-right break-all">
                                    <span className="text-xs text-boxwood/60">{row.guest.rating}</span>{' '}
                                    <NameWithStatus username={row.guest.hidden ? null : row.guest.username} after>
                                        {playerLabel(row.guest.username, t)}
                                    </NameWithStatus>
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            )}
        </section>
    );
}

/** List of the season's and nearest conference matches: one not yet played shows the start time, a running or finished one the score. */
export function MatchList({matches}: { matches: MatchRow[] }) {
    const {t, date} = useI18n();
    return (
        <Section title={t('conferences.matches')} testId="conference-matches">
            <p className="text-sm text-boxwood/75">{t('conferences.matchesRules')}</p>
            {matches.length === 0 ? (
                <EmptyState icon={<Swords size={26}/>} title={t('conferences.noMatches')}/>
            ) : (
                <ul className="flex flex-col gap-2">
                    {matches.map((m) => (
                        <li key={m.arena_id}>
                            <Link to={`/arenas/${m.arena_id}`} data-testid={`match-${m.arena_id}`}
                                  className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded border-2 bg-acacia border-acacia-dark hover:border-amber-400">
                                <span className="font-bold">
                                    {conferenceName(m.home, t)} — {conferenceName(m.guest, t)}
                                </span>
                                <span className="text-sm text-boxwood/80">
                                    {m.status === 'scheduled'
                                        ? date(m.starts_at, 'weekdayDayTime')
                                        : `${matchScore(m.home_score)} : ${matchScore(m.guest_score)}`}
                                    {' · '}{t('arenas.players', {n: m.players})}
                                </span>
                            </Link>
                        </li>
                    ))}
                </ul>
            )}
        </Section>
    );
}
