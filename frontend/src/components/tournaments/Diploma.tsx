// --- FILE: frontend/src/components/tournaments/Diploma.tsx ---
// Tournament prize-winner diploma (task 15.3): the shared award sheet (ui/AwardFrame.tsx: parchment, triple frame,
// corner scrolls, dividers, saving to PNG and printing) with a beaded medal in symmetric laurel branches in its middle.
// The whole colour scheme (paper, frames, ornaments, laurel, medal, ink) follows the place: gold, silver or bronze
// (AWARD_PALETTES). Used in TournamentsPage.tsx (TournamentView) for places 1-3 of a finished tournament. Data - only
// component props; texts - catalogue tournaments.diploma.*; no network needed.

import {useI18n} from '../../i18n';
import {AWARD_PALETTES, AwardFrame, MEDAL_CENTER} from '../ui/AwardFrame';

/** Diploma props: player name, place (1-3), format or historic tournament name, size and date. */
export interface DiplomaProps {
    name: string;
    place: number;
    format: string;
    size: number;
    date: string;
}

/** Diploma in SVG with "Save PNG" and "Print" buttons (ui/AwardFrame.tsx). */
export function Diploma({name, place, format, size, date}: DiplomaProps) {
    const {t} = useI18n();
    const c = AWARD_PALETTES[Math.min(Math.max(place, 1), 3) - 1];
    return (
        <AwardFrame palette={c} title={t('tournaments.diploma.title')} heading={t('tournaments.diploma.heading')}
                    awarded={t('tournaments.diploma.awarded')} name={name} fileName={`regence-diploma-${place}.png`}
                    saveLabel={t('tournaments.diploma.save')} printLabel={t('tournaments.diploma.print')} testId="diploma">
            <use href="#dp-branch"/>
            <use href="#dp-branch" transform={`translate(${2 * MEDAL_CENTER.x},0) scale(-1,1)`}/>
            <circle cx={MEDAL_CENTER.x} cy={MEDAL_CENTER.y} r="94" fill="none" stroke={c.accent} strokeWidth="5" strokeDasharray="1 11" strokeLinecap="round"/>
            <circle data-testid="diploma-medal" cx={MEDAL_CENTER.x} cy={MEDAL_CENTER.y} r="80" fill={c.medal} stroke={c.frame} strokeWidth="4"/>
            <circle cx={MEDAL_CENTER.x} cy={MEDAL_CENTER.y} r="68" fill="none" stroke={c.frame} strokeWidth="1.5" opacity="0.6"/>
            <text x="707" y={MEDAL_CENTER.y + 30} textAnchor="middle" fontFamily="Georgia, serif" fontSize="90" fontWeight="bold" fill={c.inkStrong}>
                {place}
            </text>
            <text x="707" y="848" textAnchor="middle" fontFamily="Georgia, serif" fontSize="40" fill={c.ink}>
                {t('tournaments.diploma.place', {place})}
            </text>
            <text x="707" y="896" textAnchor="middle" fontFamily="Georgia, serif" fontSize="28" fill={c.inkSoft}>
                {t('tournaments.diploma.event', {format, size, date})}
            </text>
        </AwardFrame>
    );
}
