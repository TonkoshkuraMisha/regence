// --- FILE: frontend/src/components/simuls/SimulsPage.tsx ---
// Simultaneous exhibitions (task 17.2, owner decision 28.11.2026), route /simuls: open and running simuls as cards
// (host, boards taken of the maximum, whether the viewer is in) and the form to host one (how many boards, the host's
// colour). A simul opens on its own page (SimulPage). Data: services/simuls.ts; the limits come from the server.

import {useCallback, useEffect, useState} from 'react';
import type {FormEvent} from 'react';
import {useNavigate} from 'react-router-dom';
import {Users} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {simulsApi} from '../../services/simuls';
import type {SimulList} from '../../services/simuls';
import {Badge, Button, Card, CardGrid, EmptyState, Page, PageHeader, Section} from '../ui';

export function SimulsPage() {
    const {t} = useI18n();
    const navigate = useNavigate();
    const [data, setData] = useState<SimulList | null>(null);
    const [boards, setBoards] = useState(10);
    const [color, setColor] = useState<'white' | 'black'>('white');
    const [error, setError] = useState<UiMessage | null>(null);

    const load = useCallback(async () => {
        try {
            setData(await simulsApi.list());
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    }, []);

    useEffect(() => {
        void load();
    }, [load]);

    const submit = async (event: FormEvent) => {
        event.preventDefault();
        try {
            const simul = await simulsApi.create(boards, color);
            navigate(`/simuls/${simul.id}`);
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };

    const range = data ? Array.from({length: data.max_boards - data.min_boards + 1}, (_, i) => data.min_boards + i) : [boards];

    return (
        <Page width="narrow" testId="simuls-page">
            <PageHeader icon={<Users size={22}/>} title={t('simuls.title')} description={t('simuls.intro')}/>
            {error && <p role="alert" className="text-rose-300 text-sm mb-3">{renderUiMessage(error, t)}</p>}
            <Section title={t('simuls.host')}>
                <form onSubmit={(e) => void submit(e)} className="flex flex-wrap items-end gap-3 text-sm" data-testid="simul-form">
                    <label className="flex flex-col gap-1">
                        <span className="text-boxwood/80">{t('simuls.boards')}</span>
                        <select value={boards} onChange={(e) => setBoards(Number(e.target.value))} data-testid="simul-boards"
                                className="px-2 py-1.5 rounded bg-black/40 border border-amber-900/60 text-boxwood-light">
                            {range.map((n) => <option key={n} value={n}>{n}</option>)}
                        </select>
                    </label>
                    <label className="flex flex-col gap-1">
                        <span className="text-boxwood/80">{t('simuls.hostColor')}</span>
                        <select value={color} onChange={(e) => setColor(e.target.value as 'white' | 'black')} data-testid="simul-color"
                                className="px-2 py-1.5 rounded bg-black/40 border border-amber-900/60 text-boxwood-light">
                            <option value="white">{t('correspondence.colors.white')}</option>
                            <option value="black">{t('correspondence.colors.black')}</option>
                        </select>
                    </label>
                    <Button type="submit" variant="primary" data-testid="simul-create">{t('simuls.create')}</Button>
                </form>
            </Section>
            <Section title={t('simuls.list')}>
                {data && data.simuls.length > 0 ? (
                    <CardGrid cols={2}>
                        {data.simuls.map((simul) => (
                            <Card key={simul.id} to={`/simuls/${simul.id}`} testId={`simul-card-${simul.id}`}
                                  title={t('simuls.cardTitle', {host: simul.host ?? '?'})}
                                  description={t('simuls.cardLine', {players: simul.players, boards: simul.max_boards})}
                                  badge={<Badge tone={simul.status === 'open' ? 'accent' : 'neutral'}>
                                      {t(`simuls.status.${simul.status}`)}
                                  </Badge>}/>
                        ))}
                    </CardGrid>
                ) : <EmptyState title={t('simuls.none')}/>}
            </Section>
        </Page>
    );
}
