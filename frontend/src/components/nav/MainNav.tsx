// Header menu (owner decision 28.11.2026): the groups of navGroups.ts as dropdown buttons. On a narrow screen (below md)
// one "Menu" button opens a panel with all groups under each other. One menu is open at a time; it closes on a click
// outside, on Escape and after moving to another page. While one menu is open, hovering another group switches to it, as
// in a menu bar. Every group shows its colour glyph; the label stands beside it from the width where the whole header
// fits (owner request 01.12.2026: words without glyphs read as plain text), narrower only the glyph with a tooltip. Like
// Lichess, the group buttons carry no
// arrow. A group the viewer sees with a single page (a guest's "Tools") is a plain link to it, not a dropdown with one
// item. "Chess legends" was a separate menu with the champions' portraits until 29.11; it is now a School page
// (/champions, learn/LegendsPage.tsx).
// Since 30.11 every group and every page has a colour glyph of our own set (ui/glyphs): the dropdown and the mobile panel
// show glyph and label side by side, larger and bolder than before, so an entry is recognised at a glance.
// A page of a feature the server has switched off (custom tournaments when CUSTOM_EVENTS_ENABLED, on since 15.12.2026, is turned off) stays out of the
// menu; the switch comes from GET /beta/config (services/beta.ts, useSiteConfig).
// A group whose items carry sections (Play since 48.24; Puzzles, School, Trainers and Community since 16.12.2026) shows each
// run under its heading, in the dropdown and in the mobile panel alike; a run without a heading after headed ones (the
// group's "All ..." page) stands below a rule, so it does not read as part of the section above it.
import {Fragment, useEffect, useRef, useState} from 'react';
import type {ReactNode} from 'react';
import {Link, useLocation} from 'react-router-dom';
import {Menu, X} from 'lucide-react';
import {useI18n} from '../../i18n';
import {useMediaQuery} from '../chessboard/hooks/useMediaQuery';
import {useSiteConfig} from '../../services/beta';
import {Glyph} from '../ui';
import {isGroupActive, NAV_GROUPS, NAV_SECTION_LABELS, sectionsOf, visibleItems} from './navGroups';
import type {NavGroup, NavItem, NavSection} from './navGroups';
import {useClickOutside} from '../../hooks/useClickOutside';

/** Header labels: from this width the whole header with labels fits (see the measurements in App.tsx). */
const LABEL = 'hidden min-[1360px]:inline';
/**
 * The same width as a media query (keep the two in step: Tailwind needs the literal class above). Where the label is on
 * screen the group has no tooltip - a native tooltip repeating the visible word was a box over the open menu (owner
 * remark 01.12.2026); where only the glyph is shown, the tooltip names the group.
 */
const LABEL_QUERY = '(min-width: 1360px)';

const PANEL = 'absolute top-full left-0 mt-3 bg-acacia border-2 border-amber-900/80 rounded-lg shadow-2xl z-50 py-1.5';
/** A menu entry: glyph and label in one row. */
const ITEM = 'flex items-center gap-3 px-4 py-2 text-[16px] font-semibold text-boxwood-light hover:bg-black/40 hover:text-amber-300 focus-visible:bg-black/40 transition outline-none whitespace-nowrap';
/** Glyph size in the dropdown and the mobile panel, CSS px. */
const ITEM_GLYPH = 28;
/** Glyph size in the header bar, beside the label or alone where the label does not fit. */
const BAR_GLYPH = 24;

interface Props {
    signedIn: boolean;
    kidMode: boolean;
}

/** A heading over a section of a dropdown or the mobile panel. */
const SECTION_HEADING = 'px-4 pt-2 pb-0.5 text-xs font-bold uppercase tracking-wider text-amber-300/80';

/** The rule above a run without a heading that follows headed sections. */
const SECTION_RULE = 'mx-4 my-1.5 border-t border-amber-300/25';

/** The items of a group, under their section headings where the group has them. */
function Sections({sections, renderItem}: { sections: NavSection[]; renderItem: (item: NavItem) => ReactNode }) {
    const {t} = useI18n();
    return sections.map((section, index) => section.id === null ? (
        <Fragment key={`rest-${index}`}>
            {index > 0 && <div role="separator" className={SECTION_RULE} data-testid="nav-section-rule"/>}
            {section.items.map(renderItem)}
        </Fragment>
    ) : (
        <div key={section.id} role="group" aria-label={t(NAV_SECTION_LABELS[section.id])}
             data-testid={`nav-section-${section.id}`}>
            <div aria-hidden="true" className={SECTION_HEADING}>{t(NAV_SECTION_LABELS[section.id])}</div>
            {section.items.map(renderItem)}
        </div>
    ));
}

/** Desktop dropdown groups and the mobile menu button with its panel. */
export function MainNav({signedIn, kidMode}: Props) {
    const {t} = useI18n();
    const location = useLocation();
    const labelsShown = useMediaQuery(LABEL_QUERY);
    const [open, setOpen] = useState<string | null>(null);
    const [mobileOpen, setMobileOpen] = useState(false);
    const rootRef = useRef<HTMLDivElement>(null);
    const {customEvents} = useSiteConfig();
    const viewer = {signedIn, kidMode, features: {customEvents}};

    useEffect(() => {
        setOpen(null);
        setMobileOpen(false);
    }, [location.key]);

    useClickOutside(rootRef, () => {
        setOpen(null);
        setMobileOpen(false);
    });
    useEffect(() => {
        const onKey = (event: KeyboardEvent) => {
            if (event.key === 'Escape') {
                setOpen(null);
                setMobileOpen(false);
            }
        };
        document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, []);

    const toggle = (id: string) => setOpen((current) => (current === id ? null : id));
    const hover = (id: string) => setOpen((current) => (current !== null ? id : current));

    const groupButton = (group: NavGroup) => {
        const label = t(group.label);
        const tooltip = labelsShown ? undefined : label;
        const active = open === group.id || isGroupActive(group, location.pathname);
        const groupClass = `flex items-center gap-1.5 transition outline-none cursor-pointer ${active ? 'text-amber-300' : 'hover:text-amber-300'}`;
        const items = visibleItems(group, viewer);
        if (items.length === 1) {
            return (
                <Link key={group.id} to={items[0].to} state={items[0].state} title={tooltip} aria-label={label}
                      data-testid={`nav-group-${group.id}`} className={groupClass}>
                    <Glyph name={group.glyph} size={BAR_GLYPH}/><span className={LABEL}>{label}</span>
                </Link>
            );
        }
        return (
            <div key={group.id} className="relative" onMouseEnter={() => hover(group.id)}>
                <button
                    type="button"
                    onClick={() => toggle(group.id)}
                    title={tooltip}
                    aria-label={label}
                    aria-haspopup="menu"
                    aria-expanded={open === group.id}
                    data-testid={`nav-group-${group.id}`}
                    className={groupClass}
                >
                    <Glyph name={group.glyph} size={BAR_GLYPH}/><span className={LABEL}>{label}</span>
                </button>
                {open === group.id && (
                    <div role="menu" aria-label={label} data-testid={`nav-panel-${group.id}`} className={`${PANEL} min-w-64`}>
                        <Sections sections={sectionsOf(items)} renderItem={(item) => (
                            <Link key={`${item.to}-${item.label}`} role="menuitem" to={item.to} state={item.state}
                                  onClick={() => setOpen(null)} className={ITEM}>
                                <Glyph name={item.glyph} size={ITEM_GLYPH}/>{t(item.label)}
                            </Link>
                        )}/>
                    </div>
                )}
            </div>
        );
    };

    return (
        <div ref={rootRef} className="flex items-center">
            <nav className="hidden md:flex items-center gap-3 2xl:gap-4 whitespace-nowrap text-[16px] font-semibold text-boxwood/90">
                {NAV_GROUPS.map(groupButton)}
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
                     className="md:hidden fixed inset-x-0 top-14 bottom-0 overflow-y-auto bg-acacia border-t-2 border-amber-900/60 z-40 px-4 py-3 flex flex-col gap-4">
                    {NAV_GROUPS.map((group) => (
                        <section key={group.id} aria-label={t(group.label)}>
                            <h2 className="flex items-center gap-2 text-amber-300 font-bold text-sm tracking-wide mb-1">
                                <Glyph name={group.glyph} size={22}/> {t(group.label)}
                            </h2>
                            <Sections sections={sectionsOf(visibleItems(group, viewer))} renderItem={(item) => (
                                <Link key={`${item.to}-${item.label}`} to={item.to} state={item.state}
                                      onClick={() => setMobileOpen(false)} className={`${ITEM} px-2`}>
                                    <Glyph name={item.glyph} size={ITEM_GLYPH}/>{t(item.label)}
                                </Link>
                            )}/>
                        </section>
                    ))}
                </div>
            )}
        </div>
    );
}
