// --- FILE: frontend/src/components/social/FriendsPage.tsx ---
// "Friends" (task 44.13, owner request of 09.12.2026): the players one follows, at hand, each with the avatar and its
// status dot (task 44.1), the marks after the name, the blitz and rapid ratings, "friends" when the follow is mutual, one's
// personal score against the player (wins and half the draws each way; owner's look 27.12.2026), a link to the
// profile and "Challenge" - the same route intent as the profile's button, so the game hall asks the terms first
// (ChallengeDialog, task 44.14). A search box filters the list by name in the browser. Data: GET /api/v1/social/following
// (socialApi.following, services/social.ts) - the server orders it, those online first; nothing is written here. Route /friends (App.tsx),
// the menu item in "Community" (nav/navGroups.ts); for signed-in players only.

import {useEffect, useMemo, useState} from 'react';
import {Link, useNavigate} from 'react-router-dom';
import {Search, Swords, Users} from 'lucide-react';
import {useI18n} from '../../i18n';
import {socialApi, type PlayerCard} from '../../services/social';
import {displayPlayerName} from '../../config/players';
import {PlayerAvatar} from '../PlayerAvatar';
import {PlayerMarks} from '../PlayerMarks';
import {Button, Page, PageHeader} from '../ui';
import {LoadFailed, useRetry} from '../ui/LoadFailed';
import {errorMessage} from '../../services/apiErrors';
import {formatPoints} from '../../services/tournamentResults';
import type {UiMessage} from '../../i18n';

/** The list, a failure to load it, or still loading. */
type Loaded = {players: PlayerCard[]} | {error: UiMessage} | null;

export function FriendsPage() {
    const {t} = useI18n();
    const navigate = useNavigate();
    const [loaded, setLoaded] = useState<Loaded>(null);
    const [query, setQuery] = useState('');
    const [attempt, retry] = useRetry();

    useEffect(() => {
        let live = true;
        socialApi.following()
            .then((answer) => { if (live) setLoaded({players: answer.players}); })
            .catch((error: unknown) => { if (live) setLoaded({error: errorMessage(error, 'common.networkError')}); });
        return () => { live = false; };
    }, [attempt]);

    const players = useMemo(() => (loaded && 'players' in loaded ? loaded.players : []), [loaded]);
    const shown = useMemo(() => {
        const needle = query.trim().toLowerCase();
        return needle ? players.filter((player) => player.username.toLowerCase().includes(needle)) : players;
    }, [players, query]);

    return (
        <Page width="narrow" testId="friends-page">
            <PageHeader title={t('friends.title')} icon={<Users size={22}/>} description={t('friends.description')}/>
            {loaded && 'error' in loaded ? (
                <LoadFailed error={loaded.error} onRetry={() => { setLoaded(null); retry(); }}/>
            ) : loaded === null ? null : players.length === 0 ? (
                <p className="text-boxwood/80" data-testid="friends-empty">{t('friends.empty')}</p>
            ) : (
                <>
                    <label className="flex items-center gap-2 px-3 py-2 rounded-md bg-black/40 border border-amber-900/60 max-w-sm">
                        <Search size={16} className="text-boxwood/60 shrink-0"/>
                        <input type="search" value={query} onChange={(event) => setQuery(event.target.value)}
                               placeholder={t('friends.search')} aria-label={t('friends.search')} data-testid="friends-search"
                               className="w-full bg-transparent outline-none text-boxwood-light placeholder:text-boxwood/50"/>
                    </label>
                    <ul className="flex flex-col gap-2" data-testid="friends-list">
                        {shown.map((player) => (
                            <li key={player.username} data-testid={`friend-${player.username}`}
                                className="flex flex-wrap items-center gap-3 px-4 py-3 rounded-lg bg-room-dark border border-acacia-dark">
                                <Link to={`/profile/${encodeURIComponent(player.username)}`} tabIndex={-1} aria-hidden="true">
                                    <PlayerAvatar username={player.username} avatar={player.avatar} sponsor={player.sponsor}
                                                  presence className="w-11 h-11 rounded-full"/>
                                </Link>
                                <div className="flex-1 min-w-0">
                                    <Link to={`/profile/${encodeURIComponent(player.username)}`}
                                          className="font-bold text-amber-200 hover:underline break-all">
                                        {displayPlayerName(player.username, t)}
                                    </Link>{' '}
                                    <PlayerMarks sponsor={player.sponsor} podium={player.podium} size={16}/>
                                    <div className="text-xs text-boxwood/70 flex flex-wrap gap-x-3">
                                        <span>{t('ratingCategory.blitz')} {player.blitz_rating}</span>
                                        <span>{t('ratingCategory.rapid')} {player.rapid_rating}</span>
                                        {player.friend && <span className="text-emerald-300">{t('friends.mutual')}</span>}
                                    </div>
                                    <Score score={player.score}/>
                                </div>
                                <Button variant="primary" size="sm" icon={<Swords size={14}/>} data-testid={`friend-challenge-${player.username}`}
                                        onClick={() => navigate('/', {state: {challenge: player.username}})}>
                                    {t('social.challenge')}
                                </Button>
                            </li>
                        ))}
                    </ul>
                    {shown.length === 0 && <p className="text-boxwood/80">{t('friends.noMatch')}</p>}
                </>
            )}
        </Page>
    );
}

/** One's personal score against the player: points each way (a draw is half), the counts on hover; none before a game. */
function Score({score}: {score?: PlayerCard['score']}) {
    const {t} = useI18n();
    if (!score) return null;
    const {wins, draws, losses} = score;
    if (wins + draws + losses === 0) {
        return <div className="text-xs text-boxwood/60" data-testid="friend-score">{t('friends.neverPlayed')}</div>;
    }
    return (
        <div className="text-sm text-boxwood-light" data-testid="friend-score" title={t('friends.scoreDetail', {wins, draws, losses})}>
            {t('friends.score', {mine: formatPoints(wins + draws / 2), theirs: formatPoints(losses + draws / 2)})}
        </div>
    );
}
