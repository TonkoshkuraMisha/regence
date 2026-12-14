// --- FILE: frontend/src/components/clubs/ClubTableSection.tsx ---
// The coach's part of the club page for the table on the club's own website (task 41.34): what the table shows, the
// secret key (made here, shown once - the server keeps only its hash; a new key replaces the old, revoke stops the
// table), the address the site asks with the key in the X-Club-Key header, and the children: in kid mode a student is
// in the table only after the guardian allows it by an e-mailed link, so the coach sees how many are allowed and can ask
// the guardians, and take a child out of the table (at the guardian's request). Data: services/clubs.ts
// (clubsApi.table*); the rules - src/services/club_table.py.

import {useEffect, useState} from 'react';
import {Copy, KeyRound, Mail} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {clubsApi, clubTableUrl} from '../../services/clubs';
import type {ClubTableAsked, ClubTableStatus} from '../../services/clubs';
import {Button} from '../ui';

export function ClubTableSection({clubId}: { clubId: number }) {
    const {t} = useI18n();
    const [status, setStatus] = useState<ClubTableStatus | null>(null);
    const [newKey, setNewKey] = useState<string | null>(null);
    const [asked, setAsked] = useState<ClubTableAsked | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [copied, setCopied] = useState<'key' | 'url' | null>(null);
    const [busy, setBusy] = useState(false);

    const load = () => clubsApi.tableStatus(clubId).then(setStatus, (err) => setError(errorMessage(err, 'common.networkError')));
    useEffect(() => {
        void load();
    }, [clubId]); // eslint-disable-line react-hooks/exhaustive-deps -- loads once per club

    const run = async (action: () => Promise<void>) => {
        setBusy(true);
        setError(null);
        try {
            await action();
            await load();
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        } finally {
            setBusy(false);
        }
    };
    const copy = (text: string, what: 'key' | 'url') => {
        navigator.clipboard?.writeText(text).then(() => setCopied(what), () => setCopied(null));
    };

    if (!status) return error ? <p role="alert" className="text-rose-300 text-sm">{renderUiMessage(error, t)}</p> : null;
    return (
        <div className="flex flex-col gap-3 text-sm" data-testid="club-table-section">
            <p className="text-boxwood/80">{t('clubs.table.intro')}</p>
            {error && <p role="alert" className="text-rose-300">{renderUiMessage(error, t)}</p>}

            {newKey && (
                <div className="flex flex-col gap-2 rounded border border-amber-600/50 bg-black/30 p-3" data-testid="club-table-new-key">
                    <p className="text-amber-200 font-bold">{t('clubs.table.keyOnce')}</p>
                    <div className="flex flex-wrap items-center gap-2">
                        <code className="break-all px-2 py-1 rounded bg-black/50 text-amber-200">{newKey}</code>
                        <Button size="sm" icon={<Copy size={13}/>} onClick={() => copy(newKey, 'key')}>
                            {t(copied === 'key' ? 'clubs.copied' : 'clubs.table.copyKey')}
                        </Button>
                    </div>
                </div>
            )}

            <div className="flex flex-col gap-1">
                <span className="text-boxwood/70">{t('clubs.table.address')}</span>
                <div className="flex flex-wrap items-center gap-2">
                    <code className="break-all px-2 py-1 rounded bg-black/40 text-amber-100" data-testid="club-table-url">
                        {clubTableUrl(clubId)}
                    </code>
                    <Button size="sm" variant="ghost" icon={<Copy size={13}/>} onClick={() => copy(clubTableUrl(clubId), 'url')}>
                        {t(copied === 'url' ? 'clubs.copied' : 'clubs.copyLink')}
                    </Button>
                </div>
                <span className="text-boxwood/60 text-xs">{t('clubs.table.header')}</span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
                <span data-testid="club-table-key-state">
                    {status.key_set ? t('clubs.table.keySet') : t('clubs.table.keyNone')}
                </span>
                <Button size="sm" icon={<KeyRound size={13}/>} disabled={busy} data-testid="club-table-make-key"
                        onClick={() => void run(async () => setNewKey((await clubsApi.tableKey(clubId)).key))}>
                    {t(status.key_set ? 'clubs.table.replaceKey' : 'clubs.table.makeKey')}
                </Button>
                {status.key_set && (
                    <Button size="sm" variant="ghost" disabled={busy} data-testid="club-table-revoke"
                            onClick={() => void run(async () => {
                                await clubsApi.tableKeyRevoke(clubId);
                                setNewKey(null);
                            })}>
                        {t('clubs.table.revoke')}
                    </Button>
                )}
            </div>

            {status.kids > 0 && (
                <div className="flex flex-col gap-2">
                    <span data-testid="club-table-kids">
                        {t('clubs.table.kids', {allowed: status.kids_allowed, kids: status.kids})}
                    </span>
                    {status.kids_allowed < status.kids && (
                        <Button size="sm" icon={<Mail size={13}/>} disabled={busy} className="self-start"
                                data-testid="club-table-ask"
                                onClick={() => void run(async () => setAsked(await clubsApi.tableConsents(clubId)))}>
                            {t('clubs.table.ask')}
                        </Button>
                    )}
                    {status.kids_without_email > 0 && (
                        <span className="text-boxwood/70" data-testid="club-table-no-email">
                            {t('clubs.table.noEmail', {count: status.kids_without_email})}
                        </span>
                    )}
                    {asked && (
                        <span role="status" className="text-emerald-200" data-testid="club-table-asked">
                            {t('clubs.table.asked', {asked: asked.asked, pending: asked.pending, noEmail: asked.no_email,
                                undeliverable: asked.undeliverable, limited: asked.limited})}
                        </span>
                    )}
                    {status.allowed.length > 0 && (
                        <ul className="flex flex-wrap gap-2" data-testid="club-table-allowed">
                            {status.allowed.map((name) => (
                                <li key={name} className="flex items-center gap-1 rounded bg-black/30 px-2 py-1">
                                    {name}
                                    <Button size="sm" variant="ghost" disabled={busy}
                                            title={t('clubs.table.withdraw')} aria-label={t('clubs.table.withdrawName', {name})}
                                            onClick={() => void run(() => clubsApi.tableWithdraw(clubId, name))}>
                                        ×
                                    </Button>
                                </li>
                            ))}
                        </ul>
                    )}
                </div>
            )}
        </div>
    );
}
