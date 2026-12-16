// --- FILE: frontend/src/components/settings/SiteSkinSection.tsx ---
// Settings: the colours of the whole site (skins, owner decision 14.12.2026) - "classic wood", the palette before
// 13.12.2026 and the default, "calm charcoal", the palette of 13.12.2026, and the skins of task 48.21 (forest, slate,
// midnight, high contrast). Each option shows a small preview painted by
// the skin itself (the tile carries data-skin, so index.css gives it that skin's tokens). The choice lives in this
// browser (config/siteSkin.ts, localStorage) and the page changes at once.

import {useState} from 'react';
import {Paintbrush} from 'lucide-react';
import {useI18n} from '../../i18n';
import {SITE_SKINS, applySiteSkin, getSavedSiteSkin} from '../../config/siteSkin';
import type {SiteSkin} from '../../config/siteSkin';

interface Props {
    sectionClass: string;
    headingClass: string;
    optionClass: (active: boolean) => string;
}

export function SiteSkinSection({sectionClass, headingClass, optionClass}: Props) {
    const {t} = useI18n();
    const [skin, setSkin] = useState<SiteSkin>(getSavedSiteSkin);
    const choose = (next: SiteSkin) => {
        applySiteSkin(next, true);
        setSkin(next);
    };
    return (
        <section className={sectionClass} data-testid="site-skin-section">
            <h2 className={headingClass}><Paintbrush size={18} className="text-amber-400" aria-hidden/> {t('settings.siteSkin')}</h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2" role="group" aria-label={t('settings.siteSkin')}>
                {SITE_SKINS.map((option) => (
                    <button key={option} type="button" aria-pressed={skin === option} data-testid={`site-skin-${option}`}
                            onClick={() => choose(option)} className={optionClass(skin === option)}>
                        <span data-skin={option} aria-hidden
                              className="w-20 h-11 shrink-0 rounded bg-room border border-black/50 p-1.5 flex items-stretch gap-1">
                            <span className="flex-1 rounded-sm bg-acacia border border-acacia-light flex flex-col justify-center gap-1 px-1.5">
                                <span className="h-1 w-full rounded-full bg-boxwood-light"/>
                                <span className="h-1 w-2/3 rounded-full bg-boxwood-dark"/>
                            </span>
                            <span className="w-2.5 rounded-sm bg-amber-500"/>
                        </span>
                        <span className="min-w-0 leading-tight break-words">{t(`settings.siteSkins.${option}`)}</span>
                    </button>
                ))}
            </div>
        </section>
    );
}
