// The homework of a coaching club (task 25.3): every homework with its title, due date, note and exercises; an exercise
// is a link to its section (activityLink) with its label from the section's catalog (activityLabel). A student sees a
// check on the exercises already done (by the course facts, services/courseProgress.ts activityDone); the coach gets a
// delete button. A homework of a child coach the viewer may not see comes without its title and note (text_hidden, task
// 39.162): it is headed "Homework" and has nothing to report.

import {Link} from 'react-router-dom';
import {Check, Trash2} from 'lucide-react';
import {useI18n} from '../../i18n';
import {activityLink} from '../../content/programs';
import {asActivity, itemKey} from '../../content/homework';
import {activityDone} from '../../services/courseProgress';
import type {CourseFacts} from '../../services/courseProgress';
import type {Assignment} from '../../services/clubs';
import {activityLabel} from '../ProgramsPage';
import {Button, EmptyState} from '../ui';
import {TextReportButton} from '../social/Civility';

interface Props {
    assignments: Assignment[];
    /** The viewer's own course facts (a student); null - no checks. */
    facts: CourseFacts | null;
    /** A student may report a homework's words to a moderator (task 46.2); the coach, its author, may not. */
    canReport?: boolean;
    /** Given to the coach: deletes a homework. */
    onDelete?: (id: number) => void;
}

export function HomeworkList({assignments, facts, onDelete, canReport = false}: Props) {
    const {t, language, date} = useI18n();
    if (assignments.length === 0) return <EmptyState title={t('clubs.noHomework')}/>;
    return (
        <ul className="flex flex-col gap-3" data-testid="club-homework">
            {assignments.map((assignment) => (
                <li key={assignment.id} className="rounded-md border border-amber-900/50 bg-black/25 p-3 flex flex-col gap-2"
                    data-testid={`homework-${assignment.id}`}>
                    <div className="flex items-baseline justify-between gap-3">
                        <h3 className="font-bold text-amber-200">{assignment.text_hidden ? t('clubs.homeworkHidden') : assignment.title}</h3>
                        <div className="flex items-center gap-2 text-xs text-boxwood/75">
                            {assignment.due_at && t('clubs.due', {date: date(assignment.due_at, 'numericDate')})}
                            {canReport && !assignment.text_hidden && <TextReportButton subject={`homework:${assignment.id}`}/>}
                            {onDelete && (
                                <Button size="sm" variant="ghost" icon={<Trash2 size={13}/>} aria-label={t('clubs.deleteHomework')}
                                        onClick={() => onDelete(assignment.id)}/>
                            )}
                        </div>
                    </div>
                    {assignment.note && <p className="text-sm text-boxwood-light whitespace-pre-line">{assignment.note}</p>}
                    <ul className="flex flex-col gap-1 text-sm">
                        {assignment.items.map((item) => {
                            const activity = asActivity(item);
                            const link = activityLink(activity);
                            const done = facts ? activityDone(activity, facts) === true : false;
                            return (
                                <li key={itemKey(item)} className="flex items-center gap-2">
                                    {done && <Check size={13} className="text-emerald-400 shrink-0" aria-label={t('programs.activityDone')}/>}
                                    <Link to={link.to} state={link.state} className="text-amber-300 hover:underline">
                                        {activityLabel(t as never, language, activity)}
                                    </Link>
                                </li>
                            );
                        })}
                    </ul>
                </li>
            ))}
        </ul>
    );
}
