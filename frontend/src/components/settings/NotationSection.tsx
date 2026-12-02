// --- FILE: frontend/src/components/settings/NotationSection.tsx ---
// Settings: how moves are written in the move lists (task 36.9) - letters (Nf3) or figurines (♘f3). The choice lives in
// this browser (services/notation.ts); the move lists follow it at once.

import {PenLine} from 'lucide-react';
import {useI18n} from '../../i18n';
import {NOTATION_STYLES, displaySan, setNotationStyle, useNotationStyle} from '../../services/notation';

/** The sample move each option shows: a knight move, so the difference is visible. */
const SAMPLE_SAN = 'Nf3';

interface Props {
    sectionClass: string;
    headingClass: string;
    optionClass: (active: boolean) => string;
}

export function NotationSection({sectionClass, headingClass, optionClass}: Props) {
    const {t} = useI18n();
    const style = useNotationStyle();
    return (
        <section className={sectionClass} data-testid="notation-section">
            <h2 className={headingClass}><PenLine size={18} className="text-amber-400" aria-hidden/> {t('settings.notation.title')}</h2>
            <div className="flex flex-wrap gap-2" role="group" aria-label={t('settings.notation.title')}>
                {NOTATION_STYLES.map((option) => (
                    <button key={option} type="button" aria-pressed={style === option} data-testid={`notation-${option}`}
                            onClick={() => setNotationStyle(option)} className={optionClass(style === option)}>
                        {t(`settings.notation.${option}`, {sample: displaySan(SAMPLE_SAN, option)})}
                    </button>
                ))}
            </div>
        </section>
    );
}
