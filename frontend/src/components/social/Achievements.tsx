// --- FILE: frontend/src/components/social/Achievements.tsx ---
// Achievements and the club title in the profile (task 17.6): unlocked ones with a date, the rest with progress.
// Data: GET /api/v1/profile/{name}/achievements (the list, progress, the club title; computed by the server) directly through fetch,
// without a token; the "this is me" flag is socialApi.relation (services/social.ts). Names and hints are the achievements.* catalogs.
// One's own unlocked achievements have a "share" button: a jump to /feed with a ready card (FeedPage.tsx). Rendered in Profile.tsx.
// Of the locked ones only the LOCKED_PREVIEW nearest to done are shown at first (visual pass, step 17: twenty locked cards
// one a row pushed the ratings 2,400 px down a phone); the rest open with one tap.

import {useEffect, useState} from 'react';
import {useNavigate} from 'react-router-dom';
import {Award, Lock, Share2} from 'lucide-react';
import {getToken} from '../../services/authToken';
import {fetchAchievements, socialApi} from '../../services/social';
import type {AchievementsData} from '../../services/social';
import {useI18n} from '../../i18n';
import {useKidMode} from '../../services/kidMode';
import type {MessageKey} from '../../i18n';
import {quietFailure} from '../../services/failures';

// How many locked achievements are shown before "show all": the nearest to done, an even count for the two-column grid.
const LOCKED_PREVIEW = 4;

/** Share of the way to a locked achievement (0..1), for showing the nearest ones first. */
const nearness = (a: { progress: number; target: number }) => (a.target > 0 ? a.progress / a.target : 0);

/** Profile achievements block: unlocked first, then locked with progress; for someone else's profile without the "share" button. */
export function Achievements({username}: { username: string }) {
    const {t} = useI18n();
    const kidMode = useKidMode();
    const navigate = useNavigate();
    const [data, setData] = useState<AchievementsData | null>(null);
    // One's own unlocked achievements can be shared in the feed (task 30.2).
    const [own, setOwn] = useState(false);
    const [allLocked, setAllLocked] = useState(false);

    useEffect(() => {
        if (!getToken()) return;
        socialApi.relation(username).then((r) => setOwn(r.self)).catch((err) => {
            quietFailure('own profile check')(err);
            setOwn(false);
        });
    }, [username]);

    useEffect(() => {
        let alive = true;
        fetchAchievements(username).then((value) => {
            if (alive) setData(value);
        });
        return () => {
            alive = false;
        };
    }, [username]);

    if (!data) return null;
    const earned = data.achievements.filter((a) => a.earned_at);
    const locked = data.achievements.filter((a) => !a.earned_at)
        .map((a, index) => ({a, index}))
        .sort((x, y) => nearness(y.a) - nearness(x.a) || x.index - y.index)
        .map(({a}) => a);
    const open = allLocked ? locked : locked.slice(0, LOCKED_PREVIEW);
    return (
        <section className="bg-acacia-dark border border-amber-900/40 p-3 rounded flex flex-col gap-2" data-testid="achievements">
            <div className="flex items-baseline justify-between gap-2">
                <h2 className="font-bold text-amber-200 flex items-center gap-1.5"><Award size={16}/> {t('achievements.heading')}</h2>
                <span className="text-sm text-amber-300" data-testid="club-title">{t(`achievements.titles.${data.title}` as MessageKey)}</span>
            </div>
            <ul className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-sm">
                {[...earned, ...open].map((a) => (
                    <li key={a.code} data-testid={`ach-${a.code}`}
                        className={`rounded px-2 py-1.5 border ${a.earned_at ? 'border-amber-600/60 bg-amber-900/20' : 'border-amber-950/60 bg-black/20 text-boxwood/60'}`}>
                        <div className="flex items-center gap-1.5 font-bold">
                            {a.earned_at ? <Award size={13} className="text-amber-400"/> : <Lock size={12}/>}
                            {t(`achievements.items.${a.code}.name` as MessageKey)}
                            {a.new && <span className="text-xs text-emerald-300">{t('achievements.new')}</span>}
                            {own && a.earned_at && !kidMode && (
                                <button type="button" aria-label={t('feed.share')} title={t('feed.share')} data-testid={`ach-share-${a.code}`}
                                        onClick={() => navigate('/feed', {state: {attach: {kind: 'achievement', ref: a.code}}})}
                                        className="ml-auto text-amber-300 hover:text-amber-100 font-normal">
                                    <Share2 size={13}/>
                                </button>
                            )}
                        </div>
                        <div className="text-xs">{t(`achievements.items.${a.code}.hint` as MessageKey)}</div>
                        {!a.earned_at && a.target > 1 && (
                            <div className="text-xs mt-0.5">{t('achievements.progress', {n: a.progress, total: a.target})}</div>
                        )}
                    </li>
                ))}
            </ul>
            {locked.length > LOCKED_PREVIEW && (
                <button type="button" onClick={() => setAllLocked((value) => !value)} data-testid="ach-toggle"
                        aria-expanded={allLocked} className="self-start text-sm text-amber-300 hover:underline">
                    {allLocked ? t('achievements.showFewer') : t('achievements.showAllLocked', {count: locked.length})}
                </button>
            )}
        </section>
    );
}
