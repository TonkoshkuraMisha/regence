// --- FILE: frontend/src/components/learn/LegendsPage.tsx ---
// "Chess legends" (route /champions, the "School" menu group; owner decision 29.11: it used to be a separate header menu
// of its own): the world champions and great players of the past as portrait cards leading to their games
// (/champions/{id}, ChampionGames.tsx), and a card for the masters of the past one can play (/masters). Data:
// config/champions.ts (CHAMPIONS_LIST - portraits, the kind of title and its years: world, FIDE, challenger or career;
// task 48.38); names come from the message catalogs.

import {Link} from 'react-router-dom';
import {Crown, Swords} from 'lucide-react';
import {useI18n} from '../../i18n';
import {CHAMPIONS_LIST} from '../../config/champions';
import type {ChampionTitle} from '../../config/champions';
import type {MessageKey} from '../../i18n';
import {Page, PageHeader} from '../ui';

/** The catalog key of the line under a card's name, by what the player held or played for. */
const TITLE_LABEL: Record<ChampionTitle, MessageKey> = {
    world: 'nav.worldChampionYears',
    fide: 'nav.fideChampionYears',
    challenger: 'nav.challengerYears',
    career: 'nav.careerYears',
};

const CARD = 'flex items-center gap-3 p-3 rounded-lg bg-black/30 hover:bg-black/45 border border-amber-900/40 hover:border-amber-600/60 transition';

/** The legends page: a grid of champion cards and the masters of the past. */
export function LegendsPage() {
    const {t} = useI18n();
    return (
        <Page testId="legends-page">
            <PageHeader title={t('nav.legends')} icon={<Crown size={24}/>} description={t('legends.intro')}/>
            <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {CHAMPIONS_LIST.map((champ) => (
                    <li key={champ.id}>
                        <Link to={`/champions/${encodeURIComponent(champ.id)}`} className={CARD} data-testid={`legend-${champ.id}`}>
                            <img loading="lazy" decoding="async" src={champ.img} alt="" referrerPolicy="no-referrer"
                                 className="w-12 h-12 object-cover rounded-md shrink-0"/>
                            <span className="flex flex-col min-w-0">
                                <span className="font-bold text-amber-200 truncate">{champ.name}</span>
                                <span className="text-xs text-boxwood/75 font-mono">
                                    {t(TITLE_LABEL[champ.title], {years: champ.years})}
                                </span>
                            </span>
                        </Link>
                    </li>
                ))}
            </ul>
            <Link to="/masters" className={CARD} data-testid="legends-masters">
                <Swords size={22} className="text-amber-400 shrink-0" aria-hidden/>
                <span className="flex flex-col min-w-0">
                    <span className="font-bold text-amber-200">{t('masters.title')}</span>
                    <span className="text-sm text-boxwood/80">{t('masters.teaser')}</span>
                </span>
            </Link>
        </Page>
    );
}
