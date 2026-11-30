// --- FILE: frontend/src/components/SponsorBadge.tsx ---
// The sponsor badge (task 25.4; since 30.11.2026 the Regence rose, owner request): a small crimson rose next to the name
// of a player who supported the project - romantic and refined, a sign to be proud of, our own drawing (not a heart, not
// a wing). It gives nothing in play. The server says who is a sponsor (the sponsor field of a player card,
// src/services/sponsors.py badge); the badge links to the support page. Used next to names in the profile, the
// leaderboard, the player search, messages and the feed; PlayerAvatar draws the matching rose-coloured ring on the photo.

import {useId} from 'react';
import {Link} from 'react-router-dom';
import {useI18n} from '../i18n';

/** Petal colours of the rose: light, crimson, deep (radial gradient from the upper left). */
const PETAL = ['#FF6B8B', '#D81E4C', '#8E0F2E'] as const;
/** The far petals, behind the cup. */
const PETAL_BACK = '#9E1236';
/** Outline of the flower and of the leaves. */
const ROSE_INK = '#4A0818';
const LEAF = ['#3FA463', '#2F8A4A'] as const;
const LEAF_INK = '#1E4D2E';

/** The rose itself: a bloom on a short stem with two leaves, drawn on a 24 x 24 canvas. */
export function SponsorRose({size = 14}: { size?: number }) {
    const id = `rose${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`;
    return (
        <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden className="shrink-0" data-glyph="sponsor-rose"
             strokeLinecap="round" strokeLinejoin="round">
            <defs>
                <radialGradient id={id} cx="0.45" cy="0.4" r="0.7">
                    <stop offset="0" stopColor={PETAL[0]}/><stop offset="0.6" stopColor={PETAL[1]}/><stop offset="1" stopColor={PETAL[2]}/>
                </radialGradient>
            </defs>
            <path d="M12 16.5V22.5" stroke={LEAF_INK} strokeWidth="2.6"/>
            <path d="M12 16.5V22.5" stroke={LEAF[0]} strokeWidth="1.2"/>
            <path d="M12 20.2C9.6 21.6 6.2 21.2 4.4 19.2C6.4 17.4 9.6 17.6 12 19.4Z" fill={LEAF[0]} stroke={LEAF_INK} strokeWidth="0.9"/>
            <path d="M12 18.6C14.2 19.8 17.4 19.4 19.2 17.4C17.2 15.8 14.2 16 12 17.8Z" fill={LEAF[1]} stroke={LEAF_INK} strokeWidth="0.9"/>
            <path d="M5.6 8.6C5 5 8.2 1.8 12 1.8S19 5 18.4 8.6C16.4 7.2 14 7 12 8C10 7 7.6 7.2 5.6 8.6Z" fill={PETAL_BACK}
                  stroke={ROSE_INK} strokeWidth="1"/>
            <path d="M9 6.2C9.8 4.4 11 3.8 12.4 3.9C13.8 4 14.8 4.8 15.2 6.2" fill="none" stroke={ROSE_INK} strokeWidth="0.9"/>
            <path d="M4.2 8.2C4 13.6 7.4 17.2 12 17.2S20 13.6 19.8 8.2C17.6 9.8 14.8 10.2 12 9.2C9.2 10.2 6.4 9.8 4.2 8.2Z"
                  fill={`url(#${id})`} stroke={ROSE_INK} strokeWidth="1"/>
            <path d="M12 9.2C9.8 10.8 8.6 13.4 9.2 16.7M12 9.2C14.2 10.8 15.4 13.4 14.8 16.7" fill="none" stroke={ROSE_INK} strokeWidth="0.9"/>
            <path d="M6 10.6C6.4 12.2 7.2 13.4 8.2 14.2" fill="none" stroke="#FFFFFF" strokeOpacity="0.55" strokeWidth="0.9"/>
        </svg>
    );
}

/**
 * The rose with a tooltip; nothing when the player is not a sponsor. link=false inside another link (a search result, a
 * conversation): a link cannot hold a link.
 */
export function SponsorBadge({sponsor, size = 16, link = true}: { sponsor?: boolean; size?: number; link?: boolean }) {
    const {t} = useI18n();
    if (!sponsor) return null;
    const rose = <SponsorRose size={size}/>;
    const className = 'inline-flex items-center align-middle';
    return link ? (
        <Link to="/support" title={t('support.badge')} aria-label={t('support.badge')} data-testid="sponsor-badge"
              className={`${className} transition hover:scale-110`}>{rose}</Link>
    ) : (
        <span title={t('support.badge')} aria-label={t('support.badge')} role="img" data-testid="sponsor-badge"
              className={className}>{rose}</span>
    );
}
