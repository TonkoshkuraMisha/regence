// --- FILE: frontend/src/components/nav/BackBar.tsx ---
// The back link under the header (owner rule of 13.12.2026: no page is a dead end). App.tsx shows it on every page but the
// board screens; the target comes from backTrail.ts by the address, unless the page names a closer place with
// useBackOverride (an arena of a player tournament goes back to the tournament). Nothing is shown on a menu page. A board
// screen on the main board shell (board/MainBoardLayout.tsx) hides the bar, so a page there without a way back of its own
// puts BackLink, the same link, in its left column (task 48.40).

import {createContext, useContext, useEffect, useState} from 'react';
import type {ReactNode} from 'react';
import {Link, useLocation} from 'react-router-dom';
import {ArrowLeft} from 'lucide-react';
import {useI18n} from '../../i18n';
import {backTarget} from './backTrail';
import type {BackTarget} from './backTrail';

interface Override {
    path: string;
    target: BackTarget;
}

const BackContext = createContext<{ override: Override | null; set: (value: Override | null) => void } | null>(null);

/** Holds the page's own back target for the bar; one per app (App.tsx). */
export function BackProvider({children}: { children: ReactNode }) {
    const [override, set] = useState<Override | null>(null);
    return <BackContext.Provider value={{override, set}}>{children}</BackContext.Provider>;
}

/** A page names its own back target (null - the address rule). It is tied to the page's address, so it never leaks to the next page. */
export function useBackOverride(target: BackTarget | null) {
    const context = useContext(BackContext);
    const {pathname} = useLocation();
    const set = context?.set;
    const to = target?.to;
    const label = target?.label;
    useEffect(() => {
        if (!set) return;
        set(to && label ? {path: pathname, target: {to, label}} : null);
        return () => set(null);
    }, [set, pathname, to, label]);
}

/** "← <parent page>" in a navigation landmark of `className`, or nothing on a menu page. */
function BackNav({className, testId}: { className: string; testId: string }) {
    const {t} = useI18n();
    const {pathname} = useLocation();
    const override = useContext(BackContext)?.override;
    const target = override && override.path === pathname ? override.target : backTarget(pathname);
    if (!target) return null;
    return (
        <nav aria-label={t('nav.back.label')} className={className} data-testid={testId}>
            <Link to={target.to} data-testid="back-link"
                  className="inline-flex items-center gap-1.5 text-sm text-boxwood/80 hover:text-amber-300 rounded px-1 -mx-1 focus-visible:outline-2 focus-visible:outline-amber-300">
                <ArrowLeft size={15} aria-hidden/>
                {t(target.label)}
            </Link>
        </nav>
    );
}

/** The bar under the header: "← <parent page>", or nothing on a menu page. */
export function BackBar() {
    return <BackNav className="w-full px-3 sm:px-5 pt-2" testId="back-bar"/>;
}

/** The same way back inside a main board shell's left column, where the bar is hidden (see the file header). */
export function BackLink() {
    return <BackNav className="self-start" testId="back-link-panel"/>;
}
