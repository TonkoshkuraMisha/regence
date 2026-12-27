// --- FILE: frontend/src/components/social/TeamsPage.tsx ---
// Teams and the seasonal league (task 17.2): the current month's league table, one's own team (roster, points, leave), team
// creation and joining someone else's. A wide window puts the league table beside one's own team (owner request 19.12).
// Data: services/teams.ts - teamsApi (/api/v1/teams: league, mine, create, join, leave); points and places are computed by the server
// (src/services/league.py), team name is 3 to 30 characters. Route - App.tsx. Any player can join a team. In kid mode the
// creation form is a short note instead (task 39.171): the server refuses a child creating a team (team_kid_mode).

import {useCallback, useEffect, useState} from 'react';
import {Shield} from 'lucide-react';
import {playerLabel} from '../PlayerNameLink';
import {TextReportButton} from './Civility';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {teamsApi} from '../../services/teams';
import type {LeagueTable, TeamView} from '../../services/teams';
import {TEAM_NAME_MAX} from '../../config/textLimits';
import {quietFailure} from '../../services/failures';
import {buttonClasses} from '../ui/Button';
import {useKidMode} from '../../services/kidMode';

/** Teams page: own team (roster and points), creation form (if there is no team) and the month's league table with joining. */
export function TeamsPage() {
    const {t} = useI18n();
    const [league, setLeague] = useState<LeagueTable | null>(null);
    const [mine, setMine] = useState<TeamView | null>(null);
    const [name, setName] = useState('');
    const [error, setError] = useState<UiMessage | null>(null);
    const loggedIn = Boolean(getToken());
    const kidMode = useKidMode();

    const load = useCallback(() => {
        teamsApi.league().then(setLeague).catch((err) => setError(errorMessage(err, 'common.networkError')));
        if (loggedIn) teamsApi.mine().then((r) => setMine(r.team)).catch(quietFailure('my team'));
    }, [loggedIn]);

    useEffect(load, [load]);

    const act = (action: () => Promise<unknown>) => {
        setError(null);
        action().then(load).catch((err) => setError(errorMessage(err, 'common.networkError')));
    };

    return (
        <div className="w-full max-w-4xl xl:max-w-7xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="teams-page">
            <header className="flex items-center gap-2">
                <Shield className="text-amber-400"/>
                <h1 className="text-2xl font-bold text-amber-200">{t('teams.title')}</h1>
            </header>
            <p className="text-boxwood/85">{t('teams.intro')}</p>
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}

            <div className="flex flex-col gap-4 xl:grid xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] xl:items-start" data-testid="teams-body">
            <div className="flex flex-col gap-4 min-w-0 xl:order-2 xl:sticky xl:top-2">
            {loggedIn && mine && (
                <section className="bg-acacia p-3 rounded-lg border-2 border-amber-700 flex flex-col gap-2" data-testid="my-team">
                    <div className="flex items-baseline justify-between gap-2">
                        <h2 className="font-bold text-amber-200">{mine.name}</h2>
                        <span className="text-sm">{t('teams.points', {n: mine.points})}</span>
                    </div>
                    <ul className="text-sm">
                        {mine.members.map((m, index) => (
                            <li key={`${m.username ?? 'hidden'}-${m.points}-${index}`} className="flex justify-between">
                                <span>{playerLabel(m.username, t)}{m.owner && <span className="text-xs text-amber-300"> · {t('teams.owner')}</span>}</span>
                                <span className="font-mono">{m.points}</span>
                            </li>
                        ))}
                    </ul>
                    <button type="button" onClick={() => act(() => teamsApi.leave())} data-testid="team-leave"
                            className="self-start text-sm text-rose-300 hover:underline">{t('teams.leave')}</button>
                </section>
            )}

            {loggedIn && !mine && kidMode && (
                <p className="text-sm text-boxwood/80" data-testid="team-create-kid-mode">{t('teams.kidCreateNote')}</p>
            )}
            {loggedIn && !mine && !kidMode && (
                <form className="flex flex-wrap gap-2 items-end" data-testid="team-create" onSubmit={(e) => {
                    e.preventDefault();
                    act(() => teamsApi.create(name));
                }}>
                    <label className="flex flex-col text-sm gap-1">{t('teams.newName')}
                        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={TEAM_NAME_MAX} data-testid="team-name"
                               className="field px-2 py-1 w-56"/>
                    </label>
                    <button type="submit" className={buttonClasses('primary', 'md')}>{t('teams.create')}</button>
                </form>
            )}

            </div>

            {league && (
                <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70 min-w-0 xl:order-1">
                    <h2 className="font-bold text-amber-200 mb-2">{t('teams.league', {season: league.season})}</h2>
                    {league.teams.length === 0 ? <p className="text-sm text-boxwood/70">{t('teams.noTeams')}</p> : (
                        <table className="data-table data-table-compact w-full text-sm" data-testid="league-table">
                            <thead>
                                <tr className="text-left text-boxwood/70"><th>#</th><th>{t('teams.team')}</th><th className="text-right">{t('teams.members')}</th><th className="text-right">{t('teams.score')}</th><th/></tr>
                            </thead>
                            <tbody>
                                {league.teams.map((team) => (
                                    <tr key={team.id} className={mine?.id === team.id ? 'bg-amber-900/30' : ''}>
                                        <td>{team.place}</td>
                                        <td>{team.name}{' '}
                                            {loggedIn && mine?.id !== team.id && <TextReportButton subject={`team:${team.id}`}/>}
                                        </td>
                                        <td className="text-right font-mono">{team.members}</td>
                                        <td className="text-right font-bold">{team.points}</td>
                                        <td className="text-right">
                                            {loggedIn && !mine && (
                                                <button type="button" onClick={() => act(() => teamsApi.join(team.id))} data-testid={`join-${team.id}`}
                                                        className="text-amber-300 hover:underline">{t('teams.join')}</button>
                                            )}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    )}
                    <p className="text-xs text-boxwood/70 mt-2">{t('teams.rules')}</p>
                </section>
            )}
            </div>
        </div>
    );
}
