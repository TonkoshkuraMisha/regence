// --- FILE: frontend/src/components/profile/RatingCards.tsx ---
// A card for each time-control rating on the profile's new header (task 44.2, variant A): the category and its rated
// games, the rating ("?" while it is provisional, task 46.6), the change over the latest games and the line of the
// rating through them (ratingTrend.ts). Data: the profile and /stats that Profile.tsx loaded; the trends -
// useRatingTrends (the rating history of each category).

import {useI18n} from '../../i18n';
import {formatRatingDelta, type PlayerStats, type UserProfile} from '../../services/profile';
import {SPARK_HEIGHT, SPARK_WIDTH} from './ratingTrend';
import {TREND_CATEGORIES, useRatingTrends} from './useRatingTrends';

// The profile field holding each category's rating.
const RATING_FIELD = {
    bullet: 'bullet_rating', blitz: 'blitz_rating', rapid: 'rapid_rating', classical: 'classical_rating',
} as const;

/** The colour of a change: a gain green, a loss red, no change quiet. */
function changeColor(change: number): string {
    if (change > 0) return 'text-emerald-400';
    if (change < 0) return 'text-red-400';
    return 'text-boxwood/60';
}

export function RatingCards({profile, stats}: { profile: UserProfile; stats: PlayerStats | null }) {
    const {t, tp} = useI18n();
    const trends = useRatingTrends(profile.username);

    return (
        <section aria-labelledby="profile-ratings-heading" className="flex flex-col gap-3" data-testid="rating-cards">
            <h2 id="profile-ratings-heading" className="font-serif text-xl font-bold text-amber-200">{t('profile.hero.ratings')}</h2>
            <div className="grid grid-cols-1 min-[420px]:grid-cols-2 lg:grid-cols-4 gap-3">
                {TREND_CATEGORIES.map((category) => {
                    const trend = trends[category];
                    const provisional = profile.provisional?.includes(category);
                    const games = stats?.rated_games?.[category];
                    return (
                        <div key={category} data-testid={`rating-card-${category}`}
                             className="min-w-0 flex flex-col gap-2 px-4 py-3.5 rounded-xl bg-room-dark border border-acacia-dark">
                            <div className="flex flex-wrap items-baseline justify-between gap-x-2 text-xs text-boxwood-dark">
                                <span className="uppercase tracking-wider font-semibold">{t(`ratingCategory.${category}`)}</span>
                                {/* No rated game yet: the card says so below, not "0 games" here as well. */}
                                {games !== undefined && games > 0 && <span>{tp('profile.hero.ratedGames', games)}</span>}
                            </div>
                            <div className="flex items-end justify-between gap-3">
                                <div className="flex items-baseline gap-2 min-w-0">
                                    <span className="font-serif text-3xl font-bold text-boxwood-light"
                                          title={provisional ? t('nav.provisional') : undefined}>
                                        {profile[RATING_FIELD[category]]}{provisional ? '?' : ''}
                                    </span>
                                    {trend && (
                                        <span className={`text-sm font-bold ${changeColor(trend.change)}`}
                                              title={tp('profile.hero.changeOver', trend.games)}
                                              data-testid={`rating-change-${category}`}>
                                            {formatRatingDelta(trend.change)}
                                        </span>
                                    )}
                                </div>
                                {trend?.line && (
                                    <svg width={SPARK_WIDTH} height={SPARK_HEIGHT} viewBox={`0 0 ${SPARK_WIDTH} ${SPARK_HEIGHT}`}
                                         aria-hidden="true" className="shrink min-w-0 text-amber-400"
                                         data-testid={`rating-line-${category}`}>
                                        <polyline points={trend.line} fill="none" stroke="currentColor" strokeWidth={2}
                                                  strokeLinejoin="round" strokeLinecap="round"/>
                                    </svg>
                                )}
                            </div>
                            {/* Always there, so a card keeps its height when the answer lands; words only without a rated game. */}
                            <div className="min-h-4 text-xs leading-4 text-boxwood/60">
                                {trend === null ? t('profile.hero.noRatedGames') : ''}
                            </div>
                        </div>
                    );
                })}
            </div>
        </section>
    );
}
