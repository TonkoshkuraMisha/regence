// --- FILE: frontend/src/components/SponsorBadge.tsx ---
// The sponsor badge (task 25.4; since 01.12.2026 the patron's wreath, the owner's choice - variant 3 of twelve): a gold
// laurel wreath around a serif monogram R of Regence next to the name of a player who supported the project - a sign to
// be proud of, our own drawing. It gives nothing in play. The server says who is a sponsor (the sponsor field of a
// player card, src/services/player_marks.py); the badge links to the support page. Shown with the other marks after a
// name by PlayerMarks.tsx; the support page wears it in its heading.
// The R is a drawn path, not text: it looks the same with every font and at 16 px.

import {Link} from 'react-router-dom';
import {useI18n} from '../i18n';
import {BADGE_INK, GOLD_LEAVES, WreathBadge} from './brand/WreathBadge';

/** The monogram's gold. */
const MONOGRAM = '#F6D36B';
/**
 * A serif capital R, 20 units tall in its own coordinates: the stem with foot and head serifs, the bowl (its counter is
 * the second subpath, cut out by the even-odd rule) and the leg ending in a small serif.
 */
const R_PATH = 'M0 0H9C13.5 0 16 2.3 16 5.4C16 8 14.2 9.8 11.5 10.4L15.5 18.2C15.9 18.9 16.4 19.2 17.2 19.2V20H11.8L7.4 10.8H6V19H8.2V20H0V19H2.2V1H0Z'
    + 'M6 1.2V9.6H8.6C10.9 9.6 12.1 8 12.1 5.4C12.1 2.8 10.9 1.2 8.6 1.2Z';

/** The patron's wreath itself: a gold wreath with the monogram R. */
export function SponsorMark({size = 18}: { size?: number }) {
    return (
        <span data-glyph="sponsor-wreath" className="inline-flex">
            <WreathBadge size={size} leaves={GOLD_LEAVES}>
                <path d={R_PATH} transform="translate(7.6 6.6) scale(0.52)" fill={MONOGRAM} fillRule="evenodd"
                      stroke={BADGE_INK} strokeWidth={1.4} strokeLinejoin="round" paintOrder="stroke"/>
            </WreathBadge>
        </span>
    );
}

/**
 * The patron's wreath with a tooltip; nothing when the player is not a sponsor. link=false inside another link (a search
 * result, a conversation): a link cannot hold a link.
 */
export function SponsorBadge({sponsor, size = 18, link = true}: { sponsor?: boolean; size?: number; link?: boolean }) {
    const {t} = useI18n();
    if (!sponsor) return null;
    const mark = <SponsorMark size={size}/>;
    const className = 'inline-flex items-center align-middle';
    return link ? (
        <Link to="/support" title={t('support.badge')} aria-label={t('support.badge')} data-testid="sponsor-badge"
              className={`${className} transition hover:scale-110`}>{mark}</Link>
    ) : (
        <span title={t('support.badge')} aria-label={t('support.badge')} role="img" data-testid="sponsor-badge"
              className={className}>{mark}</span>
    );
}
