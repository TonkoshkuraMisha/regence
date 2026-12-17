// --- FILE: frontend/src/components/social/ModerationPage.tsx ---
// Moderation (task 17.4): for a moderator - a queue (reports, fair-play flag review, appeals) and decisions; for a
// flagged player - an appeal; ReportButton - "Report" a player (in the profile).
// Data: services/moderation.ts - moderationApi (/api/v1/moderation: status me, queue, resolve decisions, appeal,
// reports); only a moderator decides and sees the queue and the product metrics (ProductMetricsPanel; checked on the
// server, src/api/moderation.py). Feedback and
// beta-invite panels live in beta/BetaAdmin.tsx. /moderation?appeal=<report id> (the link of the moderation_action
// notification, DSA statement of reasons) shows the form to disagree with that decision (DecisionAppealForm). Route - App.tsx; ReportButton is rendered by the profile and ProfileSocial.tsx.
// Task 35.5: every queue item has a "reason" field sent with the decision into the audit log (the server refuses
// mark_cheater without it); ModerationLog lists the latest decisions with their reasons.

import {useCallback, useEffect, useState} from 'react';
import {Link, useLocation} from 'react-router-dom';
import {Flag, Gavel} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {moderationApi} from '../../services/moderation';
import {FeedbackPanel, InvitesPanel} from '../beta/BetaAdmin';
import {ViolationsSummary} from './ViolationsSummary';
import {ProductMetricsPanel} from './ProductMetricsPanel';
import {ModerationLog} from './ModerationLog';
import type {ModerationAction, ModerationMe, QueueItem, ReportReason} from '../../services/moderation';
import {MODERATION_TEXT_MAX} from '../../config/textLimits';
import {showFailure} from '../../services/failures';
import {buttonClasses} from '../ui/Button';

// Reasons for reporting a player.
const REASONS: ReportReason[] = ['cheating', 'abuse', 'spam', 'other'];
// Moderator decisions per queue item kind; the set must match the server handlers (src/services/moderation.py).
const ACTIONS: Record<QueueItem['kind'], ModerationAction[]> = {
    player: ['dismiss', 'warn', 'chat_ban', 'mark_cheater'],
    message: ['dismiss', 'warn', 'chat_ban'],
    cheat_review: ['mark_cheater', 'clear_cheater'],
    appeal: ['mark_cheater', 'clear_cheater'],
    translation: ['accept', 'dismiss'],
    // Task 30.3: a report about text held back by the filter; warn and chat_ban on text also remove it.
    content: ['dismiss', 'hide', 'warn', 'chat_ban'],
    held: ['release', 'hide', 'chat_ban'],
    // Task 25.4: a sponsor claim (subject - the way, comment - the reference) is confirmed or rejected.
    sponsor_claim: ['grant_sponsor', 'dismiss'],
    // DSA: a player disagrees with a decision against them (subject "report:<id>", context - its action); another
    // moderator overturns it or keeps it.
    decision_appeal: ['overturn', 'dismiss'],
};

/** "I disagree" with a moderator's decision against oneself: a comment and the appeal (one per decision). */
function DecisionAppealForm({reportId}: { reportId: number }) {
    const {t} = useI18n();
    const [comment, setComment] = useState('');
    const [sent, setSent] = useState(false);
    const [error, setError] = useState<UiMessage | null>(null);
    const submit = async (event: React.FormEvent) => {
        event.preventDefault();
        setError(null);
        try {
            await moderationApi.appealDecision(reportId, comment);
            setSent(true);
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };
    return (
        <section className="bg-acacia p-3 rounded-lg border-2 border-amber-700 flex flex-col gap-2" data-testid="decision-appeal">
            <h2 className="font-bold text-amber-200">{t('moderation.decision.title')}</h2>
            {sent ? <p className="text-sm text-amber-300" data-testid="decision-appeal-sent">{t('moderation.decision.sent')}</p> : (
                <form className="flex flex-col gap-2" onSubmit={(e) => void submit(e)}>
                    <p className="text-sm">{t('moderation.decision.intro')}</p>
                    <textarea value={comment} onChange={(e) => setComment(e.target.value)} maxLength={MODERATION_TEXT_MAX} rows={3}
                              placeholder={t('moderation.decision.hint')} className="field px-2 py-1"
                              data-testid="decision-appeal-text"/>
                    {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
                    <button type="submit" className={buttonClasses('primary', 'md', 'self-start')}
                            data-testid="decision-appeal-send">{t('moderation.decision.send')}</button>
                </form>
            )}
        </section>
    );
}

/** "Report" a player; with messageText - report their message (direct message, task 30.1). */
export function ReportButton({username, messageText}: { username: string; messageText?: string }) {
    const {t} = useI18n();
    const [open, setOpen] = useState(false);
    const [reason, setReason] = useState<ReportReason>('abuse');
    const [comment, setComment] = useState('');
    const [done, setDone] = useState(false);
    const [error, setError] = useState<UiMessage | null>(null);
    if (done) return <span className="text-xs text-emerald-300" data-testid="report-sent">{t('moderation.reportSent')}</span>;
    return (
        <span className="flex flex-col gap-1 items-center">
            <button type="button" onClick={() => setOpen((v) => !v)} data-testid="report-open"
                    className="text-xs text-rose-300 hover:underline flex items-center gap-1"><Flag size={12}/> {t('moderation.report')}</button>
            {open && (
                <form className="flex flex-wrap gap-1.5 items-center text-xs" data-testid="report-form" onSubmit={(e) => {
                    e.preventDefault();
                    moderationApi.report(messageText === undefined
                        ? {target: username, kind: 'player', reason, comment}
                        : {target: username, kind: 'message', reason, comment, message_text: messageText.slice(0, MODERATION_TEXT_MAX)}).then(() => setDone(true))
                        .catch((err) => setError(errorMessage(err, 'common.networkError')));
                }}>
                    <select value={reason} onChange={(e) => setReason(e.target.value as ReportReason)} className="field px-1 py-0.5"
                            data-testid="report-reason">
                        {REASONS.map((r) => <option key={r} value={r}>{t(`moderation.reasons.${r}`)}</option>)}
                    </select>
                    <input value={comment} onChange={(e) => setComment(e.target.value)} maxLength={MODERATION_TEXT_MAX} placeholder={t('moderation.comment')}
                           className="field px-1 py-0.5"/>
                    <button type="submit" className="px-2 py-0.5 rounded bg-rose-800 text-white">{t('moderation.send')}</button>
                    {error && <span role="alert" className="text-rose-300">{renderUiMessage(error, t)}</span>}
                </form>
            )}
        </span>
    );
}

/** Moderation page: an appeal for a flagged player and a queue with decisions for a moderator. */
export function ModerationPage() {
    const {t} = useI18n();
    const [me, setMe] = useState<ModerationMe | null>(null);
    const [queue, setQueue] = useState<QueueItem[]>([]);
    // All open requests: the queue lists the oldest page of them (task 39.93), the heading counts every one.
    const [queueTotal, setQueueTotal] = useState(0);
    const [appealText, setAppealText] = useState('');
    // The moderator's reason per queue item (by its id) and a counter that reloads the audit log after a decision.
    const [notes, setNotes] = useState<Record<number, string>>({});
    const [decisions, setDecisions] = useState(0);
    const [error, setError] = useState<UiMessage | null>(null);
    const appealOf = Number(new URLSearchParams(useLocation().search).get('appeal')) || null;

    const load = useCallback(() => {
        moderationApi.me().then((status) => {
            setMe(status);
            if (status.is_moderator) moderationApi.queue().then((r) => {
                setQueue(r.reports);
                setQueueTotal(r.total ?? r.reports.length);
            }).catch(showFailure('common.networkError'));
        }).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, []);
    useEffect(load, [load]);

    const act = (action: Promise<unknown>) => action.then(load).catch((err) => setError(errorMessage(err, 'common.networkError')));
    const decide = (id: number, action: ModerationAction) => act(moderationApi.resolve(id, action, notes[id]).then(() => {
        setError(null);
        setDecisions((n) => n + 1);
    }));

    return (
        <div className="w-full max-w-4xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="moderation-page">
            <header className="flex items-center gap-2">
                <Gavel className="text-amber-400"/>
                <h1 className="text-2xl font-bold text-amber-200">{t('moderation.title')}</h1>
            </header>
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            {me?.chat_banned_until && <p className="text-sm text-amber-300">{t('moderation.chatBanned')}</p>}
            {appealOf && <DecisionAppealForm reportId={appealOf}/>}
            {me?.is_cheater && (
                <section className="bg-acacia p-3 rounded-lg border-2 border-rose-700 flex flex-col gap-2" data-testid="appeal">
                    <p>{t('moderation.flagged')}</p>
                    {me.open_appeal ? <p className="text-sm text-amber-300">{t('moderation.appealPending')}</p> : (
                        <form className="flex flex-col gap-2" onSubmit={(e) => {
                            e.preventDefault();
                            void act(moderationApi.appeal(appealText));
                        }}>
                            <textarea value={appealText} onChange={(e) => setAppealText(e.target.value)} maxLength={MODERATION_TEXT_MAX} rows={3}
                                      placeholder={t('moderation.appealHint')} className="field px-2 py-1" data-testid="appeal-text"/>
                            <button type="submit" className={buttonClasses('primary', 'md', 'self-start')}>{t('moderation.appeal')}</button>
                        </form>
                    )}
                </section>
            )}
            {me?.moderator_needs_two_factor && (
                <p role="status" className="rounded border border-amber-600/60 bg-amber-950/40 p-3 text-sm text-amber-100" data-testid="mod-needs-two-step">
                    {t('moderation.needsTwoStep')}{' '}
                    <Link to="/settings#two-step" className="underline text-amber-300">{t('settings.twoStep.title')}</Link>
                </p>
            )}
            {me?.moderator_needs_appointment && (
                <p role="status" className="rounded border border-amber-600/60 bg-amber-950/40 p-3 text-sm text-amber-100" data-testid="mod-needs-appointment">
                    {t('moderation.needsAppointment')}
                </p>
            )}
            {me?.is_moderator && (
                <section className="flex flex-col gap-2" data-testid="mod-queue">
                    <h2 className="font-bold text-amber-200">{t('moderation.queue', {n: queueTotal})}</h2>
                    {queueTotal > queue.length && (
                        <p className="text-xs text-boxwood/70" data-testid="mod-queue-shown">{t('moderation.queueShown', {n: queue.length})}</p>
                    )}
                    {queue.length === 0 && <p className="text-sm text-boxwood/70">{t('moderation.queueEmpty')}</p>}
                    {queue.map((item) => (
                        <article key={item.id} className="bg-black/30 rounded p-3 flex flex-col gap-1.5 text-sm" data-testid={`mod-item-${item.id}`}>
                            <div className="flex flex-wrap gap-2 items-baseline">
                                <span className="font-bold">{t(`moderation.kinds.${item.kind}`)}</span>
                                {item.target && <Link to={`/profile/${encodeURIComponent(item.target)}`} className="text-amber-300 underline">{item.target}</Link>}
                                {item.reporter && <span className="text-boxwood/70">{t('moderation.from', {name: item.reporter})}</span>}
                                <span className="text-xs text-boxwood/60">{t('moderation.targetStats', {n: item.reports_on_target, trust: item.target_trust ?? 0})}</span>
                            </div>
                            {item.subject && (
                                <span className="font-mono text-xs text-amber-200" data-testid={`mod-subject-${item.id}`}>
                                    {item.subject}{item.context ? ` · ${item.context}` : ''}
                                </span>
                            )}
                            {item.reason !== 'auto' && item.kind !== 'translation' && <span>{t(`moderation.reasons.${item.reason as ReportReason}`)}</span>}
                            {item.message_text && <blockquote className="border-l-2 border-rose-600 pl-2 italic">{item.message_text}</blockquote>}
                            {/* The server has no such message from the player (task 39.14): the quote is the reporter's word. */}
                            {item.message_verified === false && (
                                <span className="text-xs text-amber-300" data-testid={`mod-unverified-${item.id}`}>{t('moderation.unverified')}</span>
                            )}
                            {item.comment && <p className="text-boxwood/85">{item.comment}</p>}
                            {item.game_id && <Link to={`/game/${item.game_id}`} className="text-amber-300 underline self-start">{t('moderation.openGame')}</Link>}
                            <input value={notes[item.id] ?? ''} onChange={(e) => setNotes((all) => ({...all, [item.id]: e.target.value}))}
                                   maxLength={MODERATION_TEXT_MAX} placeholder={t('moderation.note')} aria-label={t('moderation.note')}
                                   className="field px-2 py-1" data-testid={`mod-note-${item.id}`}/>
                            <div className="flex flex-wrap gap-1.5">
                                {ACTIONS[item.kind].map((action) => (
                                    <button key={action} type="button" onClick={() => void decide(item.id, action)}
                                            data-testid={`act-${item.id}-${action}`}
                                            className={buttonClasses('secondary', 'sm')}>
                                        {t(`moderation.actions.${action}`)}
                                    </button>
                                ))}
                            </div>
                        </article>
                    ))}
                </section>
            )}
            {me?.is_moderator && <ModerationLog reloadKey={decisions}/>}
            {me?.is_moderator && <ViolationsSummary/>}
            {me?.is_moderator && <ProductMetricsPanel/>}
            {me?.is_moderator && <FeedbackPanel/>}
            {me?.is_moderator && <InvitesPanel/>}
            {me && !me.is_moderator && !me.is_cheater &&<p className="text-sm text-boxwood/70">{t('moderation.nothing')}</p>}
        </div>
    );
}
