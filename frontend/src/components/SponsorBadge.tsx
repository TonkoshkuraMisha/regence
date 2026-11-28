// --- FILE: frontend/src/components/SponsorBadge.tsx ---
// The sponsor badge (task 25.4, owner decision 28.11.2026): a small heart next to the name of a player who supported the
// project. It gives nothing in play. The server says who is a sponsor (the sponsor field of a player card,
// src/services/sponsors.py badge); the badge links to the support page. Used next to names in the profile, the
// leaderboard, the player search, messages and the feed; PlayerAvatar draws the matching ring on the photo.

import {Heart} from 'lucide-react';
import {Link} from 'react-router-dom';
import {useI18n} from '../i18n';

/**
 * A heart with a tooltip; nothing when the player is not a sponsor. link=false inside another link (a search result, a
 * conversation): a link cannot hold a link.
 */
export function SponsorBadge({sponsor, size = 14, link = true}: { sponsor?: boolean; size?: number; link?: boolean }) {
    const {t} = useI18n();
    if (!sponsor) return null;
    const heart = <Heart size={size} fill="currentColor" aria-hidden/>;
    const className = 'inline-flex items-center text-amber-400 align-middle';
    return link ? (
        <Link to="/support" title={t('support.badge')} aria-label={t('support.badge')} data-testid="sponsor-badge"
              className={`${className} hover:text-amber-300`}>{heart}</Link>
    ) : (
        <span title={t('support.badge')} aria-label={t('support.badge')} role="img" data-testid="sponsor-badge"
              className={className}>{heart}</span>
    );
}
