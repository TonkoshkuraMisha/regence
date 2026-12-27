// --- FILE: frontend/src/components/OperatorNotice.tsx ---
// "Who runs regence" (task 49.1): the operator and the contact address, the same block at the end of the terms, the privacy
// summary and the help page (TermsPage.tsx, PrivacyPage.tsx, HelpPage.tsx). The text is the `operator.*` keys of the i18n
// catalogs; the address comes from config/operator.ts.

import {useI18n} from '../i18n';
import {CONTACT_EMAIL} from '../config/operator';

export function OperatorNotice() {
    const {t} = useI18n();
    return (
        <section className="flex flex-col gap-1" data-testid="operator-notice">
            <h2 className="text-lg font-bold text-amber-200">{t('operator.title')}</h2>
            <p className="text-boxwood/85">
                {t('operator.body')}{' '}
                <a href={`mailto:${CONTACT_EMAIL}`} className="text-amber-400 hover:underline">{CONTACT_EMAIL}</a>
            </p>
        </section>
    );
}
