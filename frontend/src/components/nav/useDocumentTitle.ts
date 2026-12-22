// --- FILE: frontend/src/components/nav/useDocumentTitle.ts ---
// The browser tab title follows the page and the language (task 48.11): "<page> · regence chess", with the page name
// taken from the header menu (navGroups.pageLabelKey) - one registry for the menu and the title, so a new page in the
// menu gets its title too. A path outside the menu shows the site name alone; the home page has the site's own title, the
// one index.html has (task 48.25). Called once, by App.tsx.

import {useEffect} from 'react';
import {useLocation} from 'react-router-dom';
import {useI18n} from '../../i18n';
import {pageLabelKey} from './navGroups';
import {canonicalPath} from './pageLinks';

/**
 * The site name: the last part of every title and the whole title outside the menu. "regence chess", not the bare
 * "regence", which search results give to an insurance company (owner, task 48.25).
 */
export const SITE_NAME = 'regence chess';

/** The tab title of a page: its name and the site name, or the site name alone. */
export function documentTitle(pageName: string | null): string {
    return pageName ? `${pageName} · ${SITE_NAME}` : SITE_NAME;
}

export function useDocumentTitle(): void {
    const {pathname} = useLocation();
    const {t} = useI18n();
    useEffect(() => {
        if (canonicalPath(pathname) === '/') {
            document.title = t('nav.homeTitle');
            return;
        }
        const key = pageLabelKey(pathname);
        document.title = documentTitle(key ? t(key) : null);
    }, [pathname, t]);
}
