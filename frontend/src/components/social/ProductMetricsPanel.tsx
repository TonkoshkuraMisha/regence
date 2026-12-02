// Product metrics for the moderators (task 23.5; the "owner role" of the plan is the moderator role, owner's default of
// 29.11.2026): registrations of the chosen period, activation (a first game within 5 minutes and within the first day),
// retention D1/D7/D30 over the cohorts that could already have returned, the reach of the sections over all time and the
// cohorts by day. No player is named: the server sends only counts. Data - GET /moderation/metrics
// (src/services/product_metrics.py summary, the same numbers as scripts/product_metrics.py).

import {useEffect, useState} from 'react';
import {useI18n} from '../../i18n';
import type {MessageKey} from '../../i18n';
import {moderationApi} from '../../services/moderation';
import type {ProductMetrics} from '../../services/moderation';
import {showFailure} from '../../services/failures';

/** The periods the panel offers, in days. */
export const METRICS_PERIODS = [7, 30, 90] as const;

const share = (part: number, whole: number) => (whole ? `${Math.round((100 * part) / whole)}%` : '—');

export function ProductMetricsPanel() {
    const {t} = useI18n();
    const [days, setDays] = useState<number>(30);
    const [data, setData] = useState<ProductMetrics | null>(null);

    useEffect(() => {
        let cancelled = false;
        // A response without totals (a server of another version) leaves the panel hidden.
        moderationApi.metrics(days).then((r) => { if (!cancelled && r?.totals) setData(r); }).catch(showFailure('common.networkError'));
        return () => { cancelled = true; };
    }, [days]);

    if (!data) return null;
    const {totals} = data;
    return (
        <section className="bg-black/30 rounded p-4 flex flex-col gap-2 text-sm" data-testid="product-metrics">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="font-bold text-amber-200">{t('moderation.metrics.title')}</h2>
                <label className="flex items-center gap-2">
                    <span className="text-boxwood/75">{t('moderation.metrics.period')}</span>
                    <select value={days} onChange={(e) => setDays(Number(e.target.value))} data-testid="metrics-days"
                            className="px-2 py-1 rounded bg-black/40 border border-amber-900/60">
                        {METRICS_PERIODS.map((n) => <option key={n} value={n}>{t('moderation.metrics.days', {n})}</option>)}
                    </select>
                </label>
            </div>
            <p data-testid="metrics-totals">{t('moderation.metrics.totals', {
                registered: totals.registered, fast: share(totals.activated_fast, totals.registered),
                day: share(totals.activated_day, totals.registered),
            })}</p>
            <p data-testid="metrics-retention">{data.retention_days.map((n) => t('moderation.metrics.retention', {
                n, share: share(...(totals.retained[String(n)] ?? [0, 0])),
            })).join(' · ')}</p>
            <p>{t('moderation.metrics.reach', {users: data.total_users})}{' '}
                {Object.entries(data.reached).map(([kind, count]) =>
                    `${t(`moderation.metrics.sections.${kind}` as MessageKey)}: ${share(count, data.total_users)}`).join(' · ')}
            </p>
            {data.cohorts.length > 0 && (
                <div className="overflow-x-auto">
                    <table className="text-xs w-full" data-testid="metrics-cohorts">
                        <thead>
                            <tr className="text-left text-boxwood/70">
                                <th className="pr-3">{t('moderation.metrics.cohort')}</th>
                                <th className="pr-3">{t('moderation.metrics.registered')}</th>
                                <th className="pr-3">{t('moderation.metrics.fast')}</th>
                                <th className="pr-3">{t('moderation.metrics.firstDay')}</th>
                                {data.retention_days.map((n) => <th key={n} className="pr-3">D{n}</th>)}
                            </tr>
                        </thead>
                        <tbody>
                            {data.cohorts.map((cohort) => (
                                <tr key={cohort.day}>
                                    <td className="pr-3">{cohort.day}</td>
                                    <td className="pr-3">{cohort.registered}</td>
                                    <td className="pr-3">{share(cohort.activated_fast, cohort.registered)}</td>
                                    <td className="pr-3">{share(cohort.activated_day, cohort.registered)}</td>
                                    {data.retention_days.map((n) => {
                                        const returned = cohort.retained[String(n)];
                                        return (
                                            <td key={n} className="pr-3">
                                                {returned === null || returned === undefined ? '…' : share(returned, cohort.registered)}
                                            </td>
                                        );
                                    })}
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </section>
    );
}
