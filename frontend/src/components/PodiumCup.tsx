// --- FILE: frontend/src/components/PodiumCup.tsx ---
// Today's tournament cup (owner request 01.12.2026, variant 5 of the twelve wreaths): a cup in a green laurel wreath with a
// red bow - gold for a tournament won, silver for second place, bronze for third. The place is the best prize place the
// player took within the last day, in an arena, a Swiss or a tournament against the masters; the server computes it
// (the podium field, src/services/player_marks.py). Shown after the name by PlayerMarks.tsx. Our own drawing.

import {useI18n} from '../i18n';
import {BADGE_INK, GREEN_LEAVES, WreathBadge} from './brand/WreathBadge';

/** A prize place. */
export type Podium = 1 | 2 | 3;

/** Cup metal by place: light, body, deep. */
const METALS: Record<Podium, readonly [string, string, string]> = {
    1: ['#FCE7A6', '#F2BE3A', '#B9821E'],
    2: ['#F7F9FB', '#C9D3DC', '#8796A6'],
    3: ['#F1C29A', '#CD8A4E', '#8E5526'],
};
/** The bow under the wreath. */
const BOW = '#C0392B';

/** The cup in the wreath, as inline SVG; the caller names it. */
export function PodiumCupMark({place, size = 18}: { place: Podium; size?: number }) {
    const [light, body, deep] = METALS[place];
    return (
        <span data-glyph={`podium-${place}`} className="inline-flex">
            <WreathBadge size={size} leaves={GREEN_LEAVES} ribbon={BOW}>
                <g stroke={BADGE_INK} strokeWidth={0.55} strokeLinejoin="round">
                    <path d="M8.6 7.6H7.2C7.2 10 8.1 11.1 9.6 11.4M15.4 7.6H16.8C16.8 10 15.9 11.1 14.4 11.4" fill="none" stroke={body}
                          strokeWidth={0.9}/>
                    <path d="M8.4 6.4H15.6V9.4C15.6 11.8 14.1 13.4 12 13.4S8.4 11.8 8.4 9.4Z" fill={body}/>
                    <rect x={11.2} y={13.4} width={1.6} height={1.9} fill={deep}/>
                    <rect x={9.4} y={15.3} width={5.2} height={2} rx={0.5} fill={deep}/>
                    <path d="M9.9 7.6V9.4C9.9 10.6 10.4 11.4 11.1 11.9" fill="none" stroke={light} strokeWidth={0.7}/>
                </g>
            </WreathBadge>
        </span>
    );
}

/** The cup with its tooltip (which place, today); nothing when the player has no prize place today. */
export function PodiumCup({place, size = 18}: { place?: number | null; size?: number }) {
    const {t} = useI18n();
    if (place !== 1 && place !== 2 && place !== 3) return null;
    const label = t(`marks.podium${place}`);
    return (
        <span title={label} aria-label={label} role="img" data-testid="podium-cup" className="inline-flex items-center align-middle">
            <PodiumCupMark place={place} size={size}/>
        </span>
    );
}
