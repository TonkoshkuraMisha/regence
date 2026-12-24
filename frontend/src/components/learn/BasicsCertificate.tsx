// --- FILE: frontend/src/components/learn/BasicsCertificate.tsx ---
// The chess basics certificate page (task 53.8): /learn/basics/certificate. A signed-in player who has completed every
// section of the basics sees the award sheet (ui/AwardFrame.tsx, the tournament diploma's design, in gold) with their
// nick, the sections in two columns and the date the last of them was completed, to save as a picture or print. Only
// the nick - no personal data, in kid mode too. A guest is asked to sign in; a player with sections left sees how many
// and goes back to the basics with the back bar under the header (nav/BackBar.tsx, the address rule leads to
// /learn/basics). Nothing is drawn until the progress has arrived, so no "sections left" flashes first; a failed load
// says so with "Try again" (ui/LoadFailed.tsx) instead of leaving the page empty.
// Data: progress - GET /learn/progress (services/lessonProgress.ts), the nick - GET /profile/me (services/account.ts);
// the rules - content/basics/certificate.ts; texts - catalogue basics.certificate.* and the sections' titles.

import {useEffect, useState} from 'react';
import {useI18n} from '../../i18n';
import {formatDate} from '../../i18n/format';
import {getToken} from '../../services/authToken';
import {accountApi} from '../../services/account';
import {fetchLessonProgress} from '../../services/lessonProgress';
import type {LessonProgress} from '../../services/lessonProgress';
import {basicsCertificate, sectionsLeft} from '../../content/basics/certificate';
import type {SectionId} from '../../content/basics/rules';
import type {UiMessage} from '../../i18n';
import {GuestNotice} from '../GuestNotice';
import {AWARD_PALETTES, AwardFrame} from '../ui/AwardFrame';
import {LoadFailed, loadFailure, useRetry} from '../ui/LoadFailed';

/** What the page needs from the server: the progress rows by lesson id and the player's nick. */
interface Earned {
    progress: Record<string, LessonProgress>;
    name: string;
}

/** The sections stand in these columns under "for completing every section", down the first, then the second: the
 * columns' centres in the sheet's coordinates (the 1414x1000 viewBox). The rows per column follow the count of sections. */
const COLUMN_X = [470, 944];
/** The first row's baseline and the step between rows. Eight sections take four rows and end above the date's line; a
 * test holds that, so a longer course has to redesign the sheet rather than overprint the date. */
const FIRST_ROW_Y = 660;
const ROW_STEP = 46;

/** The certificate page: the sheet once every section is completed, otherwise what is left. */
export function BasicsCertificatePage() {
    const {t, language} = useI18n();
    const [earned, setEarned] = useState<Earned | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [attempt, retry] = useRetry();
    const signedIn = Boolean(getToken());

    useEffect(() => {
        const token = getToken();
        if (!token) return;
        let alive = true;
        setError(null);
        Promise.all([fetchLessonProgress(token), accountApi.me()])
            .then(([rows, me]) => alive && setEarned({progress: Object.fromEntries(rows.map((row) => [row.lesson_id, row])), name: me.username}))
            .catch((err: unknown) => alive && setError(loadFailure(err)));
        return () => {
            alive = false;
        };
    }, [attempt]);

    const certificate = earned ? basicsCertificate(earned.progress, new Date()) : null;
    const c = AWARD_PALETTES[0];
    const rows = certificate ? Math.ceil(certificate.sections.length / COLUMN_X.length) : 0;
    return (
        <div className="w-full max-w-4xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="basics-certificate-page">
            <h1 className="text-2xl font-bold text-amber-200">{t('basics.certificate.pageTitle')}</h1>
            {!signedIn && <GuestNotice text="basics.certificate.signIn"/>}
            {error && !earned && <LoadFailed error={error} onRetry={retry} testId="basics-certificate-failed"/>}
            {earned && !certificate && (
                <p className="text-boxwood/85" data-testid="basics-certificate-left">
                    {t('basics.certificate.left', {left: sectionsLeft(earned.progress)})}
                </p>
            )}
            {earned && certificate && (
                <AwardFrame palette={c} title={t('basics.certificate.title')} heading={t('basics.title')}
                            awarded={t('basics.certificate.awarded')} name={earned.name} fileName="regence-basics-certificate.png"
                            saveLabel={t('basics.certificate.save')} printLabel={t('basics.certificate.print')} testId="basics-certificate">
                    <text x="707" y="600" textAnchor="middle" fontFamily="Georgia, serif" fontSize="34" fill={c.inkMid} fontStyle="italic">
                        {t('basics.certificate.forSections')}
                    </text>
                    {certificate.sections.map((section: SectionId, i) => (
                        <text key={section} x={COLUMN_X[Math.floor(i / rows)]} y={FIRST_ROW_Y + (i % rows) * ROW_STEP}
                              textAnchor="middle" fontFamily="Georgia, serif" fontSize="34" fill={c.ink} data-testid="basics-certificate-section">
                            {t(`basics.sections.${section}.title`)}
                        </text>
                    ))}
                    <text x="707" y="880" textAnchor="middle" fontFamily="Georgia, serif" fontSize="30" fill={c.inkSoft} data-testid="basics-certificate-date">
                        {formatDate(language, certificate.date, 'long')}
                    </text>
                </AwardFrame>
            )}
        </div>
    );
}
