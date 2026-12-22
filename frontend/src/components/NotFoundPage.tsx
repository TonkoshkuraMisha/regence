// --- FILE: frontend/src/components/NotFoundPage.tsx ---
// The page for an address the site does not have (the catch-all route at the end of App.tsx). Before it an unknown
// address rendered nothing under the header: a blank page and only the back link, a dead end (found in the visual
// pass, step 7). It says so plainly and offers the way home; the header menus stay above it as on every page. A search
// engine must not index it (task 48.25): nginx answers an unknown first part of the address with 404, and this noindex
// covers the deeper unknown addresses nginx serves as the app (/learn/a/b/c).

import {Compass} from 'lucide-react';
import {useI18n} from '../i18n';
import {NOINDEX} from './nav/pageLinks';
import {ButtonLink, EmptyState, Page} from './ui';

/** "There is no such page" with a link to the main page. */
export function NotFoundPage() {
    const {t} = useI18n();
    return (
        <Page width="narrow" testId="not-found-page">
            <meta name="robots" content={NOINDEX}/>
            <EmptyState icon={<Compass size={32}/>} title={t('notFoundPage.title')} description={t('notFoundPage.text')}
                        action={<ButtonLink to="/" variant="primary" data-testid="not-found-home">{t('notFoundPage.home')}</ButtonLink>}/>
        </Page>
    );
}
