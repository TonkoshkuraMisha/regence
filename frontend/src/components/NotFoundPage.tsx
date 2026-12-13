// --- FILE: frontend/src/components/NotFoundPage.tsx ---
// The page for an address the site does not have (the catch-all route at the end of App.tsx). Before it an unknown
// address rendered nothing under the header: a blank page and only the back link, a dead end (found in the visual
// pass, step 7). It says so plainly and offers the way home; the header menus stay above it as on every page.

import {Compass} from 'lucide-react';
import {useI18n} from '../i18n';
import {ButtonLink, EmptyState, Page} from './ui';

/** "There is no such page" with a link to the main page. */
export function NotFoundPage() {
    const {t} = useI18n();
    return (
        <Page width="narrow" testId="not-found-page">
            <EmptyState icon={<Compass size={32}/>} title={t('notFoundPage.title')} description={t('notFoundPage.text')}
                        action={<ButtonLink to="/" variant="primary" data-testid="not-found-home">{t('notFoundPage.home')}</ButtonLink>}/>
        </Page>
    );
}
