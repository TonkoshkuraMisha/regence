// --- FILE: frontend/src/components/nav/TournamentTabs.tsx ---
// The tab strip of the tournament pages (task 48.24, owner decision 16.12.2026): "With people" (arenas, tournaments by
// players) and "With bots" (bot tournaments, the time machine), so a player moves between the four kinds in one click and
// sees at once which are against people. On a bot tournament page a player in a running arena also reads that a game here
// pauses it (ArenaPauseNotice, task 48.24 step 3). Each page keeps its own address; App.tsx shows the strip on those four pages
// (the place where other pages have the back link - a menu page has none). Pages and sides come from navGroups.ts (`tab`);
// the strip takes the width of the page under it (pageWidths.ts), so it lines up with that page on a wide screen too.
import {Link, useLocation} from 'react-router-dom';
import {useI18n} from '../../i18n';
import {useSiteConfig} from '../../services/beta';
import {Glyph} from '../ui';
import {ArenaPauseNotice} from '../arena/ArenaNow';
import {tournamentTabs} from './navGroups';
import {TOURNAMENT_PAGE_WIDTH} from './pageWidths';
import type {NavViewer, TournamentSide} from './navGroups';

const SIDES: TournamentSide[] = ['people', 'bots'];

/** The strip on a tournament page, or nothing on any other page. */
export function TournamentTabs({signedIn, kidMode}: { signedIn: boolean; kidMode: boolean }) {
    const {t} = useI18n();
    const {pathname} = useLocation();
    const {customEvents} = useSiteConfig();
    const viewer: NavViewer = {signedIn, kidMode, features: {customEvents}};
    const tabs = tournamentTabs(viewer);
    const side = SIDES.find((each) => tabs[each].some((item) => item.to === pathname));
    if (!side) return null;
    const width = TOURNAMENT_PAGE_WIDTH[pathname] ?? 'max-w-4xl';
    return (
        <>
        <nav aria-label={t('nav.tournamentTabs.label')} data-testid="tournament-tabs"
             className={`w-full ${width} mx-auto px-3 pt-3 flex flex-wrap gap-x-6 gap-y-2`}>
            {SIDES.map((side) => (
                <div key={side} className="flex flex-wrap items-center gap-2" data-testid={`tournament-tabs-${side}`}>
                    <span className="text-xs font-bold uppercase tracking-wider text-amber-300/80">
                        {t(`nav.tournamentTabs.${side}`)}
                    </span>
                    {tabs[side].map((item) => {
                        const current = item.to === pathname;
                        return (
                            <Link key={item.to} to={item.to} aria-current={current ? 'page' : undefined}
                                  className={`flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-sm font-semibold transition ${
                                      current ? 'border-amber-500 bg-amber-900/50 text-amber-200'
                                          : 'border-amber-900/60 text-boxwood-light hover:text-amber-300 hover:bg-black/30'}`}>
                                <Glyph name={item.glyph} size={20}/>{t(item.label)}
                            </Link>
                        );
                    })}
                </div>
            ))}
        </nav>
        {side === 'bots' && (
            <div className={`w-full ${width} mx-auto px-3 pt-2`}><ArenaPauseNotice/></div>
        )}
        </>
    );
}
