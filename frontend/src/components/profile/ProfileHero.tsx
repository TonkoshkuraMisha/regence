// --- FILE: frontend/src/components/profile/ProfileHero.tsx ---
// The profile's new header (task 44.2, variant A of the owner's choice on 08.12.2026): a cover band, a big avatar with
// the status dot (task 44.1), the name with its marks, the club title and the date of joining, the social actions
// (follow, challenge, message, block, report - ProfileSocial.tsx), a line of totals (games, the share of wins, wins /
// draws / losses, arena trophies) and a card for each rating with its trend (RatingCards.tsx). It stands next to the
// old header while the owner compares them: /profile/<name>?look=new (Profile.tsx, rule 9 of CLAUDE.md). Data: the
// profile and /stats that Profile.tsx loaded; the cards load the rating trends themselves.

import {Calendar, Trophy} from 'lucide-react';
import {useI18n, type MessageKey} from '../../i18n';
import type {PlayerStats, UserProfile} from '../../services/profile';
import {displayPlayerName} from '../../config/players';
import {PlayerAvatar} from '../PlayerAvatar';
import {PlayerMarks} from '../PlayerMarks';
import {ProfileSocial} from '../social/ProfileSocial';
import {RatingCards} from './RatingCards';

// The cover: a board of the theme's acacia squares, quieter than a playing board (the mockup's 56-px squares). Colours
// come from the theme's variables, so a skin changes them with the rest of the page.
const COVER_STYLE = {
    backgroundColor: 'var(--color-acacia-dark)',
    backgroundImage: 'repeating-conic-gradient(color-mix(in srgb, var(--color-acacia-dark) 75%, var(--color-acacia)) 0 25%, '
        + 'var(--color-acacia-dark) 0 50%)',
    backgroundSize: '56px 56px',
} as const;

/** Arena trophy colour by place (both headers draw the trophies with it). */
export const MEDAL_COLORS = {gold: 'text-amber-300', silver: 'text-slate-300', bronze: 'text-orange-400'} as const;

/** The totals of the player's games that Profile.tsx computed from /stats (or from the loaded history without them). */
export interface ProfileTotals {
    games: number;
    wins: number;
    draws: number;
    losses: number;
    /** Whole per cent of the games won. */
    winRate: number;
}

export function ProfileHero({profile, stats, totals}: {
    profile: UserProfile; stats: PlayerStats | null; totals: ProfileTotals;
}) {
    const {t, richPlural, date} = useI18n();
    const trophies = profile.arena_trophies;
    const trophyCount = trophies ? trophies.gold + trophies.silver + trophies.bronze : 0;

    return (
        <section className="w-full flex flex-col gap-5" data-testid="profile-hero">
            <div className="rounded-xl overflow-hidden border border-acacia bg-room-dark shadow-heavy">
                <div aria-hidden="true" className="h-28 sm:h-44 border-b border-acacia" style={COVER_STYLE}
                     data-testid="profile-cover"/>
                <div className="flex flex-wrap items-end gap-x-6 gap-y-3 px-4 sm:px-8 pt-3 pb-5">
                    {/* Only the avatar reaches up into the cover: the name below it never climbs over the cover's edge, however
                        many lines the chips beside it take. */}
                    <div className="shrink-0 -mt-16 sm:-mt-24">
                        <PlayerAvatar username={profile.username} avatar={profile.avatar} sponsor={profile.sponsor} presence="large"
                                      className="w-28 h-28 sm:w-36 sm:h-36 rounded-3xl border-4 border-room-dark"/>
                    </div>
                    <div className="flex-[999_1_18rem] min-w-0 flex flex-col gap-2.5 pb-1">
                        {/* A long name (up to 30 characters, no spaces) wraps inside the column instead of sticking out. */}
                        <h1 className="font-serif text-3xl sm:text-4xl font-bold leading-tight text-amber-200 break-all">
                            {displayPlayerName(profile.username, t)} <PlayerMarks sponsor={profile.sponsor} podium={profile.podium} size={26}/>
                        </h1>
                        <div className="flex flex-wrap items-center gap-2 text-sm">
                            {profile.title && (
                                <span className="px-3 py-1 rounded-full bg-acacia-dark border border-amber-800 text-amber-300 font-semibold"
                                      data-testid="profile-title">
                                    {t(`achievements.titles.${profile.title}` as MessageKey)}
                                </span>
                            )}
                            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-black/30 border border-acacia text-boxwood">
                                <Calendar size={14} className="text-amber-600" aria-hidden="true"/>
                                {t('profile.memberSince', {date: date(profile.created_at, 'long')})}
                            </span>
                        </div>
                    </div>
                    <ProfileSocial username={profile.username} kidMode={profile.kid_mode} className="justify-start pb-1"/>
                </div>
            </div>

            <div className="flex flex-wrap items-center gap-x-8 gap-y-2 px-5 py-3.5 rounded-xl bg-room-dark border border-acacia-dark text-sm text-boxwood-dark"
                 data-testid="profile-totals">
                <span>{richPlural('profile.hero.games', totals.games,
                    {count: <b className="font-mono text-lg text-boxwood-light">{totals.games}</b>})}</span>
                <span><b className="font-mono text-lg text-boxwood-light">{totals.winRate}%</b> {t('profile.hero.winShare')}</span>
                <span title={t('profile.winDrawLoss')}>
                    <b className="font-mono text-lg text-emerald-400">{totals.wins}</b>
                    <span className="text-boxwood/40"> / </span>
                    <b className="font-mono text-lg text-gray-400">{totals.draws}</b>
                    <span className="text-boxwood/40"> / </span>
                    <b className="font-mono text-lg text-red-400">{totals.losses}</b>
                </span>
                {trophies && trophyCount > 0 && (
                    <span className="flex items-center gap-3" title={t('profile.arenaTrophies')} data-testid="profile-hero-trophies">
                        {(['gold', 'silver', 'bronze'] as const).map((medal) => (
                            <span key={medal} className={`flex items-center gap-1 font-mono font-bold ${MEDAL_COLORS[medal]}`}
                                  title={t(`profile.medals.${medal}`)}>
                                <Trophy size={15} aria-label={t(`profile.medals.${medal}`)}/>{trophies[medal]}
                            </span>
                        ))}
                    </span>
                )}
            </div>

            <RatingCards profile={profile} stats={stats}/>
        </section>
    );
}
