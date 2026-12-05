// --- FILE: frontend/src/components/social/ModerationLog.tsx ---
// The moderators' audit log (task 35.5): the latest decisions, newest first - when, which moderator, what decision
// (moderation.actions names), about whom and the moderator's written reason; the owner's script actions (appointing a
// moderator, a two-step or guardian-code reset, checking a coach) show as "by the site owner". Data - GET /moderation/log
// (src/services/moderation.log, table moderation_actions); shown on the moderation page to moderators only.
// reloadKey changes after each decision on the page, so the new row appears at once.

import {useEffect, useState} from 'react';
import {Link} from 'react-router-dom';
import {useI18n} from '../../i18n';
import {moderationApi} from '../../services/moderation';
import type {ModerationLogEntry} from '../../services/moderation';
import {showFailure} from '../../services/failures';

export function ModerationLog({reloadKey}: { reloadKey: number }) {
    const {t, dateLocale} = useI18n();
    const [entries, setEntries] = useState<ModerationLogEntry[] | null>(null);

    useEffect(() => {
        let cancelled = false;
        moderationApi.log().then((r) => { if (!cancelled) setEntries(r.entries); }).catch(showFailure('common.networkError'));
        return () => { cancelled = true; };
    }, [reloadKey]);

    if (!entries) return null;
    return (
        <section className="bg-black/30 rounded p-4 flex flex-col gap-1.5 text-sm" data-testid="moderation-log">
            <h2 className="font-bold text-amber-200">{t('moderation.log.title')}</h2>
            {entries.length === 0 && <p className="text-boxwood/70">{t('moderation.log.empty')}</p>}
            {entries.map((entry) => (
                <div key={entry.id} className="flex flex-wrap gap-x-2 items-baseline" data-testid={`log-${entry.id}`}>
                    {entry.created_at && (
                        <span className="text-xs text-boxwood/60">
                            {new Date(entry.created_at).toLocaleString(dateLocale.code, {dateStyle: 'short', timeStyle: 'short'})}
                        </span>
                    )}
                    <span className="font-bold">{t(`moderation.actions.${entry.action}`)}</span>
                    {entry.target
                        ? <Link to={`/profile/${encodeURIComponent(entry.target)}`} className="text-amber-300 underline">{entry.target}</Link>
                        : <span className="text-boxwood/60">{t('moderation.log.deleted')}</span>}
                    <span className="text-boxwood/70">
                        {entry.by_owner ? t('moderation.log.byOwner') : t('moderation.log.by', {name: entry.moderator ?? t('moderation.log.deleted')})}
                    </span>
                    {entry.note && <span className="italic text-boxwood/85" data-testid={`log-note-${entry.id}`}>{entry.note}</span>}
                </div>
            ))}
        </section>
    );
}
