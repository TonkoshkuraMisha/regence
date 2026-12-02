// --- FILE: frontend/src/components/social/ModerationTransparency.tsx ---
// The public moderation report (task 36.5, EU Digital Services Act arts. 15 and 24): over the last 30 days or the last
// year - notices from people by reason, requests raised by automation (the civility filter, the fair-play check),
// decisions by kind, objections filed and upheld, and the median time from a notice to a decision. Counts only, no names.
// Data: GET /moderation/transparency (src/services/moderation_report.transparency) via services/moderation.ts. Shown on
// the transparency page (TransparencyPage.tsx), open without sign-in.

import {useEffect, useState} from 'react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {MessageKey, UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {moderationApi, TRANSPARENCY_PERIODS} from '../../services/moderation';
import type {ModerationTransparencyReport, TransparencyPeriod} from '../../services/moderation';

const CELL = 'py-1 pr-3';

/** Rows "label - count" sorted by count, largest first. */
function rows(counts: Record<string, number>): [string, number][] {
    return Object.entries(counts).sort((a, b) => b[1] - a[1]);
}

export function ModerationTransparency() {
    const {t, language} = useI18n();
    const [days, setDays] = useState<TransparencyPeriod>(TRANSPARENCY_PERIODS[0]);
    const [report, setReport] = useState<ModerationTransparencyReport | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);

    useEffect(() => {
        let alive = true;
        setError(null);
        moderationApi.transparency(days).then((data) => {
            if (alive) setReport(data);
        }, (err) => {
            if (alive) setError(errorMessage(err, 'common.networkError'));
        });
        return () => {
            alive = false;
        };
    }, [days]);

    const number = (value: number) => value.toLocaleString(language);
    const table = (counts: Record<string, number>, label: (key: string) => string) => (
        <table className="text-sm">
            <tbody>
            {rows(counts).map(([key, count]) => (
                <tr key={key}><td className={CELL}>{label(key)}</td><td className="py-1 text-right tabular-nums">{number(count)}</td></tr>
            ))}
            </tbody>
        </table>
    );

    return (
        <div className="flex flex-col gap-3" data-testid="moderation-transparency">
            <p className="text-sm text-boxwood/85">{t('moderation.transparency.intro')}</p>
            <div role="group" aria-label={t('moderation.transparency.period')} className="flex gap-2">
                {TRANSPARENCY_PERIODS.map((period) => (
                    <button key={period} type="button" onClick={() => setDays(period)} aria-pressed={days === period}
                            className={`min-h-11 px-3 rounded border text-sm ${days === period
                                ? 'border-amber-500 bg-amber-900/40 text-amber-100' : 'border-amber-900/60 text-boxwood/85'}`}>
                        {t(`moderation.transparency.days${period}` as MessageKey)}
                    </button>
                ))}
            </div>
            {error && <p role="alert" className="text-rose-300 text-sm">{renderUiMessage(error, t)}</p>}
            {report && (
                <div className="grid gap-4 sm:grid-cols-2">
                    <div>
                        <h3 className="font-bold text-amber-200">{t('moderation.transparency.notices', {count: number(report.notices)})}</h3>
                        {table(report.notices_by_reason, (key) => t(`moderation.reasons.${key}` as MessageKey))}
                        <p className="text-sm text-boxwood/85 mt-1">
                            {report.median_hours_to_decision === null ? t('moderation.transparency.noDecisions')
                                : t('moderation.transparency.median', {hours: number(report.median_hours_to_decision)})}
                        </p>
                    </div>
                    <div>
                        <h3 className="font-bold text-amber-200">{t('moderation.transparency.decisions', {count: number(report.decisions)})}</h3>
                        {table(report.decisions_by_action, (key) => t(`moderation.transparency.actions.${key}` as MessageKey))}
                    </div>
                    <div>
                        <h3 className="font-bold text-amber-200">{t('moderation.transparency.automated')}</h3>
                        {table(report.automated, (key) => t(`moderation.transparency.automatedKinds.${key}` as MessageKey))}
                    </div>
                    <div>
                        <h3 className="font-bold text-amber-200">{t('moderation.transparency.appeals')}</h3>
                        <p className="text-sm">{t('moderation.transparency.appealsLine', {
                            filed: number(report.appeals_filed), upheld: number(report.appeals_upheld),
                        })}</p>
                    </div>
                </div>
            )}
        </div>
    );
}
