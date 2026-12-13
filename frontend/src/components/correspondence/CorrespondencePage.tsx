// --- FILE: frontend/src/components/correspondence/CorrespondencePage.tsx ---
// Correspondence games (task 17.2, owner decision 28.11.2026), route /correspondence: the player's games in progress
// (own move first), challenges to the player, the player's own challenges, open challenges of others, recently finished
// games, and the form of a new challenge (a player by name or open to anyone, days per move, colour). A game opens on
// its own page (CorrespondenceGamePage). Data: services/correspondence.ts (/api/v1/correspondence); the rules and
// limits are the server's (src/services/correspondence.py), the days choices come from it too. The vacation section is
// VacationPanel.tsx (task 35.19).

import {useCallback, useEffect, useState} from 'react';
import type {FormEvent} from 'react';
import {Link} from 'react-router-dom';
import {Mail} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {correspondenceApi} from '../../services/correspondence';
import type {ChallengeColor, CorrespondenceChallenge, CorrespondenceGame, CorrespondenceOverview} from '../../services/correspondence';
import {Badge, Button, EmptyState, Page, PageHeader, Section} from '../ui';
import {VacationPanel} from './VacationPanel';
import {confirmAction} from '../../services/confirm';

const COLORS: ChallengeColor[] = ['random', 'white', 'black'];

/** The opponent's name in a game for the viewer. */
function opponentOf(game: CorrespondenceGame): string {
    const other = game.my_color === 'white' ? game.black : game.white;
    return other.username ?? '?';
}

export function CorrespondencePage() {
    const {t, date} = useI18n();
    const [data, setData] = useState<CorrespondenceOverview | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [opponent, setOpponent] = useState('');
    const [days, setDays] = useState(3);
    const [color, setColor] = useState<ChallengeColor>('random');
    const [busy, setBusy] = useState(false);

    const load = useCallback(async () => {
        try {
            setData(await correspondenceApi.overview());
            setError(null);
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    }, []);

    useEffect(() => {
        void load();
    }, [load]);

    const act = async (action: () => Promise<unknown>) => {
        setBusy(true);
        try {
            await action();
            await load();
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        } finally {
            setBusy(false);
        }
    };

    const submit = (event: FormEvent) => {
        event.preventDefault();
        const name = opponent.trim();
        void act(async () => {
            await correspondenceApi.challenge(name || null, days, color);
            setOpponent('');
        });
    };

    const when = (iso: string | null) => (iso ? date(iso, 'dayTime') : '');

    const gameRow = (game: CorrespondenceGame) => (
        <li key={game.id}>
            <Link to={`/correspondence/${game.id}`} data-testid={`corr-game-${game.id}`}
                  className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-md bg-black/25 hover:bg-black/40 border border-amber-900/40 transition">
                <span className="font-semibold text-amber-200">{t('correspondence.vs', {name: opponentOf(game)})}</span>
                <span className="flex items-center gap-2 text-xs text-boxwood/80">
                    {game.status === 'active' && (game.my_turn
                        ? <Badge tone="accent">{t('correspondence.yourTurn')}</Badge>
                        : <Badge>{t('correspondence.theirTurn')}</Badge>)}
                    {game.status === 'active' && game.turn_deadline && t('correspondence.deadline', {time: when(game.turn_deadline)})}
                    {game.status === 'finished' && game.result}
                </span>
            </Link>
        </li>
    );

    const challengeRow = (challenge: CorrespondenceChallenge, kind: 'incoming' | 'outgoing' | 'open') => (
        <li key={challenge.id} data-testid={`corr-challenge-${challenge.id}`}
            className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-md bg-black/25 border border-amber-900/40">
            <span className="text-sm">
                {kind === 'outgoing'
                    ? (challenge.to ? t('correspondence.toPlayer', {name: challenge.to}) : t('correspondence.openChallenge'))
                    : t('correspondence.fromPlayer', {name: challenge.from ?? '?'})}
                {' · '}{t('correspondence.daysOption', {days: challenge.days})}
                {' · '}{t(`correspondence.colors.${challenge.color}`)}
            </span>
            <span className="flex gap-2">
                {kind !== 'outgoing' && (
                    <Button size="sm" variant="primary" disabled={busy}
                            onClick={() => void act(() => correspondenceApi.accept(challenge.id))}>
                        {t('correspondence.accept')}
                    </Button>
                )}
                {kind !== 'open' && (
                    <Button size="sm" disabled={busy} onClick={() => void confirmAction(t('correspondence.withdrawConfirm')).then((yes) => yes && act(() => correspondenceApi.withdraw(challenge.id)))}>
                        {t(kind === 'incoming' ? 'correspondence.decline' : 'correspondence.cancel')}
                    </Button>
                )}
            </span>
        </li>
    );

    return (
        <Page width="narrow" testId="correspondence-page">
            <PageHeader icon={<Mail size={22}/>} title={t('correspondence.title')} description={t('correspondence.intro')}/>
            {error && <p role="alert" className="text-rose-300 text-sm mb-3">{renderUiMessage(error, t)}</p>}

            <Section title={t('correspondence.newChallenge')}>
                <form onSubmit={submit} className="flex flex-wrap items-end gap-3 text-sm" data-testid="corr-form">
                    <label className="flex flex-col gap-1">
                        <span className="text-boxwood/80">{t('correspondence.opponent')}</span>
                        <input value={opponent} onChange={(e) => setOpponent(e.target.value)} maxLength={50}
                               placeholder={t('correspondence.opponentHint')} data-testid="corr-opponent"
                               className="px-2 py-1.5 rounded bg-black/40 border border-amber-900/60 text-boxwood-light"/>
                    </label>
                    <label className="flex flex-col gap-1">
                        <span className="text-boxwood/80">{t('correspondence.days')}</span>
                        <select value={days} onChange={(e) => setDays(Number(e.target.value))} data-testid="corr-days"
                                className="px-2 py-1.5 rounded bg-black/40 border border-amber-900/60 text-boxwood-light">
                            {(data?.days_options ?? [days]).map((d) => (
                                <option key={d} value={d}>{t('correspondence.daysOption', {days: d})}</option>
                            ))}
                        </select>
                    </label>
                    <label className="flex flex-col gap-1">
                        <span className="text-boxwood/80">{t('correspondence.color')}</span>
                        <select value={color} onChange={(e) => setColor(e.target.value as ChallengeColor)} data-testid="corr-color"
                                className="px-2 py-1.5 rounded bg-black/40 border border-amber-900/60 text-boxwood-light">
                            {COLORS.map((c) => <option key={c} value={c}>{t(`correspondence.colors.${c}`)}</option>)}
                        </select>
                    </label>
                    <Button type="submit" variant="primary" disabled={busy} data-testid="corr-send">
                        {t('correspondence.send')}
                    </Button>
                </form>
            </Section>

            {data && (
                <>
                    <Section title={t('correspondence.active')}>
                        {data.active.length
                            ? <ul className="flex flex-col gap-1.5">{data.active.map(gameRow)}</ul>
                            : <EmptyState title={t('correspondence.noGames')}/>}
                    </Section>
                    {data.incoming.length > 0 && (
                        <Section title={t('correspondence.incoming')}>
                            <ul className="flex flex-col gap-1.5">{data.incoming.map((c) => challengeRow(c, 'incoming'))}</ul>
                        </Section>
                    )}
                    {data.outgoing.length > 0 && (
                        <Section title={t('correspondence.outgoing')}>
                            <ul className="flex flex-col gap-1.5">{data.outgoing.map((c) => challengeRow(c, 'outgoing'))}</ul>
                        </Section>
                    )}
                    <Section title={t('correspondence.open')}>
                        {data.open.length
                            ? <ul className="flex flex-col gap-1.5">{data.open.map((c) => challengeRow(c, 'open'))}</ul>
                            : <EmptyState title={t('correspondence.noOpen')}/>}
                    </Section>
                    <VacationPanel vacation={data.vacation} busy={busy}
                                   onBook={(vacationDays) => void act(() => correspondenceApi.vacation(vacationDays))}/>
                    {data.finished.length > 0 && (
                        <Section title={t('correspondence.finished')}>
                            <ul className="flex flex-col gap-1.5">{data.finished.map(gameRow)}</ul>
                        </Section>
                    )}
                </>
            )}
        </Page>
    );
}
