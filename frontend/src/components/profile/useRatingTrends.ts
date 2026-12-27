// --- FILE: frontend/src/components/profile/useRatingTrends.ts ---
// The rating trends of the four time-control categories for the profile's rating cards (task 44.2): the latest
// TREND_GAMES points of each from GET /profile/<name>/rating-history (profileApi.ratingHistory), four small requests at
// once. A failed request leaves only its card without a trend (quietFailure); ratingTrend.ts computes the trend.

import {useEffect, useState} from 'react';
import {profileApi, type RatingCategory} from '../../services/profile';
import {quietFailure} from '../../services/failures';
import {ratingTrend, TREND_GAMES, type RatingTrend} from './ratingTrend';

/** The categories with a rating card, in the order of the profile's ratings. */
export const TREND_CATEGORIES: readonly RatingCategory[] = ['bullet', 'blitz', 'rapid', 'classical'];

/** A category's trend: missing while it loads or after a failure, null when the category has no rated game yet. */
export type RatingTrends = Partial<Record<RatingCategory, RatingTrend | null>>;

/** The trends of the player's categories; another player's page starts from none (the state remembers whose they are). */
export function useRatingTrends(username: string): RatingTrends {
    const [loaded, setLoaded] = useState<{ username: string; trends: RatingTrends }>({username, trends: {}});

    useEffect(() => {
        let cancelled = false;
        for (const category of TREND_CATEGORIES) {
            profileApi.ratingHistory(username, category, TREND_GAMES)
                .then((data) => {
                    if (cancelled) return;
                    const trend = ratingTrend(Array.isArray(data?.points) ? data.points : []);
                    setLoaded((current) => ({
                        username,
                        trends: {...(current.username === username ? current.trends : {}), [category]: trend},
                    }));
                })
                .catch(quietFailure('profile rating trend'));
        }
        return () => {
            cancelled = true;
        };
    }, [username]);

    return loaded.username === username ? loaded.trends : {};
}
