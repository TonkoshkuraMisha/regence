// --- FILE: frontend/src/components/correspondence/VacationPanel.tsx ---
// Correspondence vacation (task 35.19, owner decision 03.12.2026: 14 days a year), on the /correspondence page: the days
// left this year and booking whole days from now, or the end of the vacation in progress. While it lasts the player's
// deadlines do not run; it cannot be cut short. The state comes from the server (CorrespondenceOverview.vacation); the
// page books it through services/correspondence.ts and reloads.

import {useState} from 'react';
import {format, parseISO} from 'date-fns';
import {useI18n} from '../../i18n';
import type {VacationState} from '../../services/correspondence';
import {Button, Section} from '../ui';

interface Props {
    vacation: VacationState;
    busy: boolean;
    onBook: (days: number) => void;
}

/** The vacation section: on vacation - until when; otherwise the days left and a booking form. */
export function VacationPanel({vacation, busy, onBook}: Props) {
    const {t, dateLocale} = useI18n();
    const [days, setDays] = useState(Math.min(7, Math.max(1, vacation.days_left)));
    const choices = Array.from({length: vacation.days_left}, (_, i) => i + 1);

    return (
        <Section title={t('correspondence.vacation.title')}>
            <div className="flex flex-col gap-2 text-sm" data-testid="corr-vacation">
                {vacation.until ? (
                    <p className="text-amber-200" data-testid="corr-vacation-until">
                        {t('correspondence.vacation.until', {date: format(parseISO(vacation.until), 'PPp', {locale: dateLocale})})}
                    </p>
                ) : (
                    <>
                        <p className="text-boxwood/85" data-testid="corr-vacation-left">
                            {t('correspondence.vacation.left', {left: vacation.days_left, total: vacation.days_per_year})}
                        </p>
                        {vacation.days_left > 0 && (
                            <div className="flex flex-wrap items-end gap-3">
                                <select value={days} onChange={(e) => setDays(Number(e.target.value))}
                                        aria-label={t('correspondence.vacation.days')} data-testid="corr-vacation-days"
                                        className="px-2 py-1.5 rounded bg-black/40 border border-amber-900/60 text-boxwood-light">
                                    {choices.map((d) => (
                                        <option key={d} value={d}>{t('correspondence.vacation.daysOption', {days: d})}</option>
                                    ))}
                                </select>
                                <Button variant="secondary" disabled={busy} onClick={() => onBook(days)}
                                        data-testid="corr-vacation-book">
                                    {t('correspondence.vacation.book')}
                                </Button>
                            </div>
                        )}
                    </>
                )}
                <p className="text-xs text-boxwood/70">{t('correspondence.vacation.note')}</p>
            </div>
        </Section>
    );
}
