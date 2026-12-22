// --- FILE: frontend/src/components/settings/SiteSkinSection.tsx ---
// Settings: the colours of the whole site (skins, owner decision 14.12.2026) - "classic wood", the palette before
// 13.12.2026 and the default, "calm charcoal", the palette of 13.12.2026, and the skins of task 48.21 (forest, slate,
// midnight, high contrast, and the style skins of 22.12.2026 - Art Deco, Bauhaus, Nordic, ink and vermilion, manuscript,
// terminal, royal velvet). Each option shows a small preview painted by the skin itself (the tile carries data-skin, so
// index.css gives it that skin's colours, heading face - the "Aa" - and corners) and a one-line note on its idea. The
// heading faces load when this section opens (config/siteSkin.ts SKIN_FONTS). The choice lives in this browser
// (localStorage) and the page changes at once.

import {useEffect, useState} from 'react';
import {Paintbrush} from 'lucide-react';
import {useI18n} from '../../i18n';
import {SITE_SKINS, applySiteSkin, getSavedSiteSkin, loadSkinFont, loadSkinStyles} from '../../config/siteSkin';
import type {SiteSkin} from '../../config/siteSkin';

interface Props {
    sectionClass: string;
    headingClass: string;
    optionClass: (active: boolean) => string;
}

export function SiteSkinSection({sectionClass, headingClass, optionClass}: Props) {
    const {t} = useI18n();
    const [skin, setSkin] = useState<SiteSkin>(getSavedSiteSkin);
    // The previews are painted by every skin, with its heading face: the skins' stylesheet and the faces load with the
    // section (once; the browser caches them).
    useEffect(() => {
        void loadSkinStyles();
        SITE_SKINS.forEach(loadSkinFont);
    }, []);
    const choose = (next: SiteSkin) => {
        void applySiteSkin(next, true);
        setSkin(next);
    };
    return (
        <section className={sectionClass} data-testid="site-skin-section">
            <h2 className={headingClass}><Paintbrush size={18} className="text-amber-400" aria-hidden/> {t('settings.siteSkin')}</h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-2" role="group" aria-label={t('settings.siteSkin')}>
                {SITE_SKINS.map((option) => (
                    <button key={option} type="button" aria-pressed={skin === option} data-testid={`site-skin-${option}`}
                            onClick={() => choose(option)} className={optionClass(skin === option)}>
                        <span data-skin={option} aria-hidden data-testid={`site-skin-preview-${option}`}
                              className="w-24 h-14 shrink-0 rounded-md bg-room border border-black/50 p-1.5 flex items-stretch gap-1">
                            <span className="flex-1 rounded-sm bg-acacia border border-acacia-light flex items-center gap-1.5 px-1.5">
                                <span className="font-serif text-lg leading-none font-semibold text-amber-200">{t('settings.siteSkinSample')}</span>
                                <span className="flex-1 flex flex-col justify-center gap-1">
                                    <span className="h-1 w-full rounded-full bg-boxwood-light"/>
                                    <span className="h-1 w-2/3 rounded-full bg-boxwood-dark"/>
                                </span>
                            </span>
                            <span className="w-2.5 rounded-sm bg-amber-500"/>
                        </span>
                        <span className="min-w-0 leading-tight break-words flex flex-col gap-0.5">
                            <span>{t(`settings.siteSkins.${option}`)}</span>
                            <span className="text-xs text-boxwood-dark font-normal">{t(`settings.siteSkinNotes.${option}`)}</span>
                        </span>
                    </button>
                ))}
            </div>
        </section>
    );
}
