// --- FILE: frontend/src/components/SupportPage.tsx ---
// "Support the project" (task 25.4, owner decision 28.11.2026: no paid plans, voluntary donations and a sponsor badge
// without any advantage in play), route /support, open to guests too. It lists the ways to support from the server
// (platform links and crypto wallets with a copy button) or says they are coming; a signed-in player tells the
// moderators they have supported (the way and the transaction id or platform name) and sees their claims; a moderator's
// confirmation gives the badge (SponsorBadge, the patron's wreath with the monogram R; the page heading wears it too). Data: services/support.ts.

import {useCallback, useEffect, useState} from 'react';
import type {FormEvent} from 'react';
import {Copy} from 'lucide-react';
import {renderUiMessage, useI18n} from '../i18n';
import type {MessageKey, UiMessage} from '../i18n';
import {errorMessage} from '../services/apiErrors';
import {getToken} from '../services/authToken';
import {supportApi} from '../services/support';
import type {SupportInfo, SupportMethod} from '../services/support';
import {GuestNotice} from './GuestNotice';
import {SponsorBadge, SponsorMark} from './SponsorBadge';
import {Badge, Button, buttonClasses, EmptyState, Page, PageHeader, Section} from './ui';

/** The label of a way: the platform name, or the network of a wallet. */
function methodLabel(method: SupportMethod, t: (key: MessageKey, params?: Record<string, string>) => string): string {
    return method.kind === 'crypto'
        ? t('support.kinds.crypto', {network: method.network ?? ''})
        : t(`support.kinds.${method.kind}` as MessageKey);
}

export function SupportPage() {
    const {t} = useI18n();
    const signedIn = Boolean(getToken());
    const [info, setInfo] = useState<SupportInfo | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [method, setMethod] = useState('');
    const [reference, setReference] = useState('');
    const [copied, setCopied] = useState<string | null>(null);
    const [sent, setSent] = useState(false);

    const load = useCallback(async () => {
        try {
            const data = await supportApi.get();
            setInfo(data);
            setMethod((current) => current || data.methods[0]?.key || '');
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    }, []);

    useEffect(() => {
        void load();
    }, [load]);

    const copy = (address: string) => {
        void navigator.clipboard?.writeText(address).then(() => setCopied(address), () => undefined);
    };

    const submit = async (event: FormEvent) => {
        event.preventDefault();
        setError(null);
        try {
            await supportApi.claim(method, reference.trim());
            setReference('');
            setSent(true);
            await load();
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };

    return (
        <Page width="narrow" testId="support-page">
            <PageHeader icon={<SponsorMark size={30}/>} title={t('support.title')} description={t('support.intro')}/>
            {error && <p role="alert" className="text-rose-300 text-sm mb-3">{renderUiMessage(error, t)}</p>}
            {info?.sponsor && (
                <p className="mb-3 flex items-center gap-2 text-amber-300 font-semibold" data-testid="support-thanks">
                    <SponsorBadge sponsor size={18} link={false}/> {t('support.thanks')}
                </p>
            )}
            <Section title={t('support.ways')}>
                {info && info.methods.length > 0 ? (
                    <ul className="flex flex-col gap-2" data-testid="support-methods">
                        {info.methods.map((m) => (
                            <li key={m.key} className="flex flex-wrap items-center gap-2 px-3 py-2 rounded-md bg-black/25 border border-amber-900/40">
                                <span className="font-semibold text-amber-200">{methodLabel(m, t)}</span>
                                {m.url && (
                                    <a href={m.url} target="_blank" rel="noopener noreferrer" className={buttonClasses('primary', 'sm')}>
                                        {t('support.open')}
                                    </a>
                                )}
                                {m.address && (
                                    <>
                                        <code className="text-xs break-all text-boxwood-light">{m.address}</code>
                                        <Button size="sm" icon={<Copy size={13}/>} onClick={() => copy(m.address!)}>
                                            {t(copied === m.address ? 'support.copied' : 'support.copy')}
                                        </Button>
                                    </>
                                )}
                            </li>
                        ))}
                    </ul>
                ) : <EmptyState title={t('support.soon')}/>}
            </Section>
            {info && info.methods.length > 0 && (
                <Section title={t('support.claimTitle')}>
                    <p className="text-sm text-boxwood/85 mb-2">{t('support.claimIntro')}</p>
                    {signedIn ? (
                        <form onSubmit={(e) => void submit(e)} className="flex flex-wrap items-end gap-3 text-sm" data-testid="support-claim">
                            <label className="flex flex-col gap-1">
                                <span className="text-boxwood/80">{t('support.way')}</span>
                                <select value={method} onChange={(e) => setMethod(e.target.value)} data-testid="support-method"
                                        className="px-2 py-1.5 rounded bg-black/40 border border-amber-900/60 text-boxwood-light">
                                    {info.methods.map((m) => <option key={m.key} value={m.key}>{methodLabel(m, t)}</option>)}
                                </select>
                            </label>
                            <label className="flex flex-col gap-1 grow">
                                <span className="text-boxwood/80">{t('support.reference')}</span>
                                <input value={reference} onChange={(e) => setReference(e.target.value)} maxLength={200}
                                       data-testid="support-reference"
                                       className="px-2 py-1.5 rounded bg-black/40 border border-amber-900/60 text-boxwood-light"/>
                            </label>
                            <Button type="submit" variant="primary" disabled={!reference.trim()} data-testid="support-send">
                                {t('support.send')}
                            </Button>
                        </form>
                    ) : <GuestNotice text="support.guest"/>}
                    {sent && <p className="text-emerald-300 text-sm mt-2" role="status">{t('support.sent')}</p>}
                    {info.claims.length > 0 && (
                        <ul className="flex flex-col gap-1 mt-3 text-sm" data-testid="support-claims">
                            {info.claims.map((c) => (
                                <li key={c.id} className="flex items-center gap-2">
                                    <Badge tone={c.action === 'grant_sponsor' ? 'success' : c.status === 'open' ? 'accent' : 'neutral'}>
                                        {t(c.action === 'grant_sponsor' ? 'support.claimGranted'
                                            : c.status === 'open' ? 'support.claimOpen' : 'support.claimDeclined')}
                                    </Badge>
                                    <span className="text-boxwood/85 truncate">{c.reference}</span>
                                </li>
                            ))}
                        </ul>
                    )}
                </Section>
            )}
        </Page>
    );
}
