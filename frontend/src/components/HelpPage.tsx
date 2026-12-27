// --- FILE: frontend/src/components/HelpPage.tsx ---
// "Help" (task 49.9): answers to the questions players ask most often - a forgotten password or guardian code, reports,
// fair play, kid mode, one's data, a problem - with links to the rules, the terms and the privacy summary. The text is
// the `help.*` keys of the i18n catalogs; what it describes lives in AuthModal.tsx (password reset), Settings (kid mode,
// data, deletion), the report flags (components/social/Civility.tsx) and ReportProblem. Open without sign-in; linked
// from "About" (About.tsx); links to the accessibility statement (AccessibilityPage.tsx). Ends with who runs the site and
// its contact address (OperatorNotice.tsx, task 49.1). Route is App.tsx.

import {Link} from 'react-router-dom';
import {LifeBuoy} from 'lucide-react';
import {useI18n} from '../i18n';
import {OperatorNotice} from './OperatorNotice';

const QUESTIONS = ['q1', 'q2', 'q3', 'q4', 'q5', 'q6', 'q7', 'q8'] as const;

export function HelpPage() {
    const {t} = useI18n();
    return (
        <article className="max-w-2xl mx-auto w-full px-4 py-6 flex flex-col gap-4" data-testid="help-page">
            <h1 className="text-2xl font-bold text-amber-200 flex items-center gap-2"><LifeBuoy size={22}/> {t('help.title')}</h1>
            <p className="text-boxwood/85">{t('help.intro')}</p>
            {QUESTIONS.map((question) => (
                <section key={question} className="flex flex-col gap-1">
                    <h2 className="text-lg font-bold text-amber-200">{t(`help.${question}Title`)}</h2>
                    <p className="text-boxwood/85">{t(`help.${question}Body`)}</p>
                </section>
            ))}
            <OperatorNotice/>
            <nav className="flex flex-wrap gap-4 text-sm">
                <Link to="/rules" className="text-amber-400 hover:underline">{t('help.rules')}</Link>
                <Link to="/terms" className="text-amber-400 hover:underline">{t('help.terms')}</Link>
                <Link to="/privacy" className="text-amber-400 hover:underline">{t('help.privacy')}</Link>
                <Link to="/accessibility" className="text-amber-400 hover:underline">{t('help.accessibility')}</Link>
            </nav>
        </article>
    );
}
