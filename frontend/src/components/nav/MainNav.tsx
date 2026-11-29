// Header menu (owner decision 28.11.2026): the groups of navGroups.ts as dropdown buttons, plus "Chess legends" with the
// champions' portraits (config/champions.ts) and the masters of the past. On a narrow screen (below md) one "Menu" button
// opens a panel with all groups under each other. One menu is open at a time; it closes on a click outside, on Escape
// and after moving to another page. While one menu is open, hovering another group switches to it, as in a menu bar.
// Labels are visible from the width where the whole header fits; narrower, icons with tooltips take their place (never both:
// eight icons next to the words made the header busy, 29.11). Like Lichess, the group buttons carry no arrow (seven arrows
// would push the labels off a laptop screen); only "Chess legends" keeps one. A group the viewer sees with a single page
// (a guest's "Tools") is a plain link to it, not a dropdown with one item.

import {useEffect, useRef, useState} from 'react';
import {Link, useLocation} from 'react-router-dom';
import {ChevronDown, Crown, Menu, X} from 'lucide-react';
import {useI18n} from '../../i18n';
import {CHAMPIONS_LIST} from '../../config/champions';
import {isGroupActive, NAV_GROUPS, visibleItems} from './navGroups';
import type {NavGroup} from './navGroups';

/** The champions menu next to the groups. */
const LEGENDS = 'legends';
/** Header labels: from this width the whole header with labels fits (see the measurements in App.tsx). */
const LABEL = 'hidden min-[1360px]:inline';
/** A group icon is shown only where its label is hidden. */
const ICON = 'min-[1360px]:hidden';
/** The longest label ("Chess legends") appears later for a signed-in player, whose header holds more icons. */
const LEGENDS_LABEL_SIGNED_IN = 'hidden min-[1500px]:inline';
const LEGENDS_ICON_SIGNED_IN = 'min-[1500px]:hidden';

const PANEL = 'absolute top-full left-0 mt-3 bg-[#261C14] border-2 border-amber-900/80 rounded-lg shadow-2xl z-50 py-1';
const ITEM = 'block px-4 py-2 text-[15px] text-boxwood/90 hover:bg-black/40 hover:text-amber-300 transition outline-none whitespace-nowrap';

interface Props {
    signedIn: boolean;
    kidMode: boolean;
}

/** Desktop dropdown groups, the legends menu and the mobile menu button with its panel. */
export function MainNav({signedIn, kidMode}: Props) {
    const {t} = useI18n();
    const location = useLocation();
    const [open, setOpen] = useState<string | null>(null);
    const [mobileOpen, setMobileOpen] = useState(false);
    const rootRef = useRef<HTMLDivElement>(null);
    const viewer = {signedIn, kidMode};

    useEffect(() => {
        setOpen(null);
        setMobileOpen(false);
    }, [location.key]);

    useEffect(() => {
        const onDown = (event: MouseEvent) => {
            if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
                setOpen(null);
                setMobileOpen(false);
            }
        };
        const onKey = (event: KeyboardEvent) => {
            if (event.key === 'Escape') {
                setOpen(null);
                setMobileOpen(false);
            }
        };
        document.addEventListener('mousedown', onDown);
        document.addEventListener('keydown', onKey);
        return () => {
            document.removeEventListener('mousedown', onDown);
            document.removeEventListener('keydown', onKey);
        };
    }, []);

    const toggle = (id: string) => setOpen((current) => (current === id ? null : id));
    const hover = (id: string) => setOpen((current) => (current !== null ? id : current));
    const legendsActive = location.pathname.startsWith('/champions');

    const groupButton = (group: NavGroup) => {
        const Icon = group.icon;
        const label = t(group.label);
        const active = open === group.id || isGroupActive(group, location.pathname);
        const groupClass = `flex items-center gap-1.5 transition outline-none cursor-pointer ${active ? 'text-amber-300' : 'hover:text-amber-300'}`;
        const items = visibleItems(group, viewer);
        if (items.length === 1) {
            return (
                <Link key={group.id} to={items[0].to} state={items[0].state} title={label} aria-label={label}
                      data-testid={`nav-group-${group.id}`} className={groupClass}>
                    <Icon size={17} className={ICON}/> <span className={LABEL}>{label}</span>
                </Link>
            );
        }
        return (
            <div key={group.id} className="relative" onMouseEnter={() => hover(group.id)}>
                <button
                    type="button"
                    onClick={() => toggle(group.id)}
                    title={label}
                    aria-label={label}
                    aria-haspopup="menu"
                    aria-expanded={open === group.id}
                    data-testid={`nav-group-${group.id}`}
                    className={groupClass}
                >
                    <Icon size={17} className={ICON}/> <span className={LABEL}>{label}</span>
                </button>
                {open === group.id && (
                    <div role="menu" aria-label={label} data-testid={`nav-panel-${group.id}`} className={`${PANEL} min-w-56`}>
                        {items.map((item) => (
                            <Link key={`${item.to}-${item.label}`} role="menuitem" to={item.to} state={item.state}
                                  onClick={() => setOpen(null)} className={ITEM}>
                                {t(item.label)}
                            </Link>
                        ))}
                    </div>
                )}
            </div>
        );
    };

    const legendsLabel = t('nav.legends');
    return (
        <div ref={rootRef} className="flex items-center">
            <nav className="hidden md:flex items-center gap-3 2xl:gap-4 whitespace-nowrap text-[15px] font-semibold text-boxwood/90">
                {NAV_GROUPS.map(groupButton)}
                <div className="relative" onMouseEnter={() => hover(LEGENDS)}>
                    <button
                        type="button"
                        onClick={() => toggle(LEGENDS)}
                        title={legendsLabel}
                        aria-label={legendsLabel}
                        aria-haspopup="menu"
                        aria-expanded={open === LEGENDS}
                        data-testid="nav-group-legends"
                        className={`flex items-center gap-1.5 transition outline-none cursor-pointer ${
                            open === LEGENDS || legendsActive ? 'text-amber-300' : 'hover:text-amber-300'}`}
                    >
                        <Crown size={17} className={signedIn ? LEGENDS_ICON_SIGNED_IN : ICON}/>
                        <span className={signedIn ? LEGENDS_LABEL_SIGNED_IN : LABEL}>{legendsLabel}</span>
                        <ChevronDown size={13} className={`transition-transform ${open === LEGENDS ? 'rotate-180' : ''}`}/>
                    </button>
                    {open === LEGENDS && (
                        <div role="menu" aria-label={legendsLabel}
                             className={`${PANEL} w-80 max-h-[75vh] overflow-y-auto [&::-webkit-scrollbar]:w-1.5 [&::-webkit-scrollbar-track]:bg-transparent [&::-webkit-scrollbar-thumb]:bg-amber-900/50`}>
                            {CHAMPIONS_LIST.map((champ) => (
                                <Link key={champ.id} role="menuitem" to={`/champions/${encodeURIComponent(champ.id)}`}
                                      onClick={() => setOpen(null)}
                                      className="flex items-center gap-3.5 px-4 py-2.5 hover:bg-black/40 transition border-b border-amber-900/30 group outline-none">
                                    <img src={champ.img} alt={champ.name} referrerPolicy="no-referrer"
                                         className="w-11 h-11 object-cover rounded-md shadow border border-amber-900/50 group-hover:border-amber-500/60 transition shrink-0"/>
                                    <div className="flex flex-col min-w-0">
                                        <span className="font-bold text-amber-200 text-[15px] group-hover:text-white transition truncate">{champ.name}</span>
                                        <span className="text-xs text-boxwood/70 font-mono group-hover:text-amber-400 transition">
                                            {t(champ.worldChampion ? 'nav.worldChampionYears' : 'nav.careerYears', {years: champ.years})}
                                        </span>
                                    </div>
                                </Link>
                            ))}
                            {/* Catalogue of masters of the past (task 28.5): participants of historical tournaments. */}
                            <Link to="/masters" role="menuitem" onClick={() => setOpen(null)} data-testid="nav-masters"
                                  className="flex flex-col gap-0.5 px-4 py-2.5 hover:bg-black/40 transition outline-none">
                                <span className="font-bold text-amber-200 text-[15px]">{t('masters.title')}</span>
                                <span className="text-xs text-boxwood/70">{t('masters.teaser')}</span>
                            </Link>
                        </div>
                    )}
                </div>
            </nav>

            <button
                type="button"
                onClick={() => setMobileOpen((value) => !value)}
                title={t('nav.menu')}
                aria-label={t('nav.menu')}
                aria-expanded={mobileOpen}
                data-testid="nav-mobile-toggle"
                className="md:hidden p-2 rounded-md text-boxwood/85 hover:text-amber-300 hover:bg-black/30 transition cursor-pointer"
            >
                {mobileOpen ? <X size={20}/> : <Menu size={20}/>}
            </button>
            {mobileOpen && (
                <div data-testid="nav-mobile-panel"
                     className="md:hidden fixed inset-x-0 top-14 bottom-0 overflow-y-auto bg-[#261C14] border-t-2 border-amber-900/60 z-40 px-4 py-3 flex flex-col gap-4">
                    {NAV_GROUPS.map((group) => {
                        const Icon = group.icon;
                        return (
                            <section key={group.id} aria-label={t(group.label)}>
                                <h2 className="flex items-center gap-2 text-amber-300 font-bold text-sm uppercase tracking-wide mb-1">
                                    <Icon size={16}/> {t(group.label)}
                                </h2>
                                {visibleItems(group, viewer).map((item) => (
                                    <Link key={`${item.to}-${item.label}`} to={item.to} state={item.state}
                                          onClick={() => setMobileOpen(false)} className={`${ITEM} px-2`}>
                                        {t(item.label)}
                                    </Link>
                                ))}
                            </section>
                        );
                    })}
                    <section aria-label={legendsLabel}>
                        <h2 className="flex items-center gap-2 text-amber-300 font-bold text-sm uppercase tracking-wide mb-1">
                            <Crown size={16}/> {legendsLabel}
                        </h2>
                        {CHAMPIONS_LIST.map((champ) => (
                            <Link key={champ.id} to={`/champions/${encodeURIComponent(champ.id)}`}
                                  onClick={() => setMobileOpen(false)} className={`${ITEM} px-2`}>
                                {champ.name}
                            </Link>
                        ))}
                    </section>
                </div>
            )}
        </div>
    );
}
