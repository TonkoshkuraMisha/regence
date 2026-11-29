// The coach's homework form (task 25.3): a title, a note, an optional due date and the exercises picked from the
// homework catalogue (content/homework.ts), grouped by kind. The limit of exercises comes from the server
// (club_rules.MAX_ITEMS); the server checks everything again.

import {useMemo, useState} from 'react';
import type {FormEvent} from 'react';
import {Plus, X} from 'lucide-react';
import {useI18n} from '../../i18n';
import {HOMEWORK_KINDS, asActivity, homeworkCatalog, itemKey} from '../../content/homework';
import type {HomeworkItem} from '../../content/homework';
import type {AssignmentDraft} from '../../services/clubs';
import {activityLabel} from '../ProgramsPage';
import {Button} from '../ui';

const FIELD = 'px-2 py-1.5 rounded bg-black/40 border border-amber-900/60 text-boxwood-light';

interface Props {
    maxItems: number;
    onSubmit: (draft: AssignmentDraft) => Promise<boolean>;
}

export function AssignmentForm({maxItems, onSubmit}: Props) {
    const {t, language} = useI18n();
    const [title, setTitle] = useState('');
    const [note, setNote] = useState('');
    const [due, setDue] = useState('');
    const [items, setItems] = useState<HomeworkItem[]>([]);
    const [pick, setPick] = useState('');

    const label = (item: HomeworkItem) => activityLabel(t as never, language, asActivity(item));
    const groups = useMemo(() => {
        const catalog = homeworkCatalog();
        return HOMEWORK_KINDS.map((kind) => ({
            kind,
            items: catalog.filter((item) => item.kind === kind)
                .map((item) => ({item, text: activityLabel(t as never, language, asActivity(item))}))
                .sort((a, b) => a.text.localeCompare(b.text, language)),
        })).filter((group) => group.items.length > 0);
    }, [t, language]);

    const add = () => {
        const [kind, id] = pick.split(':');
        if (!kind || !id || items.length >= maxItems || items.some((item) => itemKey(item) === pick)) return;
        setItems([...items, {kind: kind as HomeworkItem['kind'], id}]);
        setPick('');
    };

    const submit = async (event: FormEvent) => {
        event.preventDefault();
        if (items.length === 0) return;
        // A due date is the end of the chosen day in the coach's time zone.
        const dueAt = due ? new Date(`${due}T23:59:00`).toISOString() : null;
        if (await onSubmit({title, note, due_at: dueAt, items})) {
            setTitle('');
            setNote('');
            setDue('');
            setItems([]);
        }
    };

    return (
        <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-2 text-sm" data-testid="homework-form">
            <label className="flex flex-col gap-1">
                <span className="text-boxwood/80">{t('clubs.homeworkTitle')}</span>
                <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={80} required
                       data-testid="homework-title" className={FIELD}/>
            </label>
            <label className="flex flex-col gap-1">
                <span className="text-boxwood/80">{t('clubs.note')}</span>
                <textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} rows={2} className={FIELD}/>
            </label>
            <label className="flex flex-col gap-1 self-start">
                <span className="text-boxwood/80">{t('clubs.dueDate')}</span>
                <input type="date" value={due} onChange={(e) => setDue(e.target.value)} className={FIELD}/>
            </label>
            <div className="flex flex-wrap items-end gap-2">
                <label className="flex flex-col gap-1 grow min-w-0">
                    <span className="text-boxwood/80">{t('clubs.exercise', {count: items.length, max: maxItems})}</span>
                    <select value={pick} onChange={(e) => setPick(e.target.value)} data-testid="homework-pick" className={FIELD}>
                        <option value="">{t('clubs.chooseExercise')}</option>
                        {groups.map((group) => (
                            <optgroup key={group.kind} label={t(`clubs.kinds.${group.kind}`)}>
                                {group.items.map(({item, text}) => (
                                    <option key={itemKey(item)} value={itemKey(item)}>{text}</option>
                                ))}
                            </optgroup>
                        ))}
                    </select>
                </label>
                <Button icon={<Plus size={14}/>} onClick={add} disabled={!pick || items.length >= maxItems}
                        data-testid="homework-add">
                    {t('clubs.addExercise')}
                </Button>
            </div>
            {items.length > 0 && (
                <ul className="flex flex-col gap-1" data-testid="homework-items">
                    {items.map((item) => (
                        <li key={itemKey(item)} className="flex items-center gap-2">
                            <span className="text-boxwood-light">{label(item)}</span>
                            <Button size="sm" variant="ghost" icon={<X size={13}/>} aria-label={t('clubs.removeExercise')}
                                    onClick={() => setItems(items.filter((other) => itemKey(other) !== itemKey(item)))}/>
                        </li>
                    ))}
                </ul>
            )}
            <Button type="submit" variant="primary" className="self-start" disabled={items.length === 0}
                    data-testid="homework-submit">
                {t('clubs.give')}
            </Button>
        </form>
    );
}
