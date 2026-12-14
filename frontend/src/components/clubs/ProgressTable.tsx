// The coach's progress table of a coaching club (task 25.3): a row per student with the puzzle, blitz and rapid
// ratings, the games of the last days (the window comes from the server, clubs.ACTIVE_DAYS) and, for each of the latest
// SHOWN_HOMEWORK homeworks, how many of its exercises the student has done - by the same activityDone rule as the
// Grand Course (services/courseProgress.ts) over the student's facts from the server.

import {useI18n} from '../../i18n';
import {asActivity} from '../../content/homework';
import {activityDone} from '../../services/courseProgress';
import type {Assignment, ClubProgress} from '../../services/clubs';
import {EmptyState} from '../ui';

/** How many latest homeworks get a column. */
export const SHOWN_HOMEWORK = 4;

interface Props {
    progress: ClubProgress;
    assignments: Assignment[];
}

export function ProgressTable({progress, assignments}: Props) {
    const {t} = useI18n();
    const shown = assignments.slice(0, SHOWN_HOMEWORK);
    if (progress.students.length === 0) return <EmptyState title={t('clubs.noStudents')}/>;
    return (
        <div className="overflow-x-auto">
            <table className="data-table w-full text-sm" data-testid="club-progress">
                <thead>
                    <tr className="text-left text-boxwood/75">
                        <th className="py-1 pr-3">{t('clubs.student')}</th>
                        <th className="py-1 pr-3">{t('clubs.puzzles')}</th>
                        <th className="py-1 pr-3">{t('clubs.blitz')}</th>
                        <th className="py-1 pr-3">{t('clubs.rapid')}</th>
                        <th className="py-1 pr-3">{t('clubs.games', {days: progress.active_days})}</th>
                        {shown.map((a) => <th key={a.id} className="py-1 pr-3 max-w-32 truncate" title={a.title}>{a.title}</th>)}
                    </tr>
                </thead>
                <tbody>
                    {progress.students.map((row) => (
                        <tr key={row.username} className="border-t border-amber-900/40" data-testid={`progress-${row.username}`}>
                            <td className="py-1 pr-3 text-amber-200">{row.username}</td>
                            <td className="py-1 pr-3">{row.puzzle_rating}</td>
                            <td className="py-1 pr-3">{row.ratings.blitz}</td>
                            <td className="py-1 pr-3">{row.ratings.rapid}</td>
                            <td className="py-1 pr-3">{row.games_recent}</td>
                            {shown.map((a) => {
                                const done = a.items.filter((item) => activityDone(asActivity(item), row.facts) === true).length;
                                const all = done === a.items.length;
                                return (
                                    <td key={a.id} className={`py-1 pr-3 ${all ? 'text-emerald-400 font-bold' : ''}`}>
                                        {t('clubs.doneOf', {done, total: a.items.length})}
                                    </td>
                                );
                            })}
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}
