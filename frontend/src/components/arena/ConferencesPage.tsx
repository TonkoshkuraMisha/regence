// --- FILE: frontend/src/components/arena/ConferencesPage.tsx ---
// Conferences (task 33.6): /conferences shows the Conference Cup of the current season (month) and the choice of one's country. The country
// determines the conference; the player's points in any arena count for their conference. The player specifies the country themselves:
// the hint (a country from the server or from the browser language) is only offered and is sent nowhere without a click.
// Under the Cup are the season's conference matches and the nearest ones (ConferenceMatches.tsx); a wide window puts the
// choice of one's country beside them (owner request 19.12: seen without scrolling).
// Data: services/conferences.ts, conferencesApi.page (GET /api/v1/conferences: the Cup, the country table, one's own profile,
// matches) and setCountry (PUT /api/v1/conferences/me); the country name comes from the browser (Intl.DisplayNames). Route is App.tsx.
// The conference is determined only by the country; changing the conference is available no more than once per season (the rule and the can_change flag
// are computed by the server). The sum of points of the conference's best top_players participants counts toward the arena standings.
// Only conferences with min_players players show in the Cup and the matches (task 41.14; the server filters): until then
// the page says how many players the player's own conference has.

import {useCallback, useEffect, useMemo, useState} from 'react';
import {Link} from 'react-router-dom';
import {Globe} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {conferencesApi, countryName, localeCountry} from '../../services/conferences';
import type {ConferencesData} from '../../services/conferences';
import {MatchList} from './ConferenceMatches';
import {buttonClasses} from '../ui/Button';
import {GuestNotice} from '../GuestNotice';

/** Conferences page: the season Cup, matches and the country choice form (for a signed-in player; a guest gets an invitation to sign in). */
export function ConferencesPage() {
    const {t, language} = useI18n();
    const [data, setData] = useState<ConferencesData | null>(null);
    const [choice, setChoice] = useState('');
    const [error, setError] = useState<UiMessage | null>(null);
    const loggedIn = Boolean(getToken());

    const load = useCallback(() => {
        conferencesApi.page().then((page) => {
            setData(page);
            setChoice(page.me?.country ?? '');
        }).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, []);
    useEffect(load, [load]);

    // Countries in the alphabet of the interface language.
    const countries = useMemo(() => Object.keys(data?.countries ?? {})
        .map((code) => ({code, name: countryName(code, language)}))
        .sort((a, b) => a.name.localeCompare(b.name, language)), [data, language]);

    if (!data) return error ? <p role="alert" className="p-4 text-rose-300">{renderUiMessage(error, t)}</p> : null;

    const me = data.me;
    const save = (country: string | null) => {
        setError(null);
        conferencesApi.setCountry(country).then(load).catch((err) => setError(errorMessage(err, 'common.networkError')));
    };
    // The hint only while no country is specified and only from countries that can be chosen.
    const hinted = data.suggested_country ?? localeCountry();
    const suggestion = me && !me.country && hinted && data.countries[hinted] ? hinted : null;
    const chosenConference = choice ? data.countries[choice] : null;
    const myConference = data.conferences.find((c) => c.key === me?.conference);

    return (
        <div className="w-full max-w-4xl xl:max-w-7xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="conferences-page">
            <Link to="/arenas" className="text-sm text-amber-400 hover:underline">{t('arenas.title')}</Link>
            <header className="flex items-center gap-2">
                <Globe className="text-amber-400 shrink-0"/>
                <h1 className="text-2xl font-bold text-amber-200">{t('conferences.title')}</h1>
            </header>
            <p className="text-boxwood/85">{t('conferences.intro')}</p>
            <p className="text-sm text-boxwood/75">{t('conferences.rules', {n: data.top_players})}</p>
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}

            {data.table.length === 0 && (
                <p className="text-sm text-boxwood/85" data-testid="conferences-gathering">
                    {t('conferences.gathering', {min: data.min_players})}
                </p>
            )}
            {myConference && !myConference.open && (
                <p className="text-sm text-amber-200" data-testid="my-conference-gathering">
                    {t('conferences.yoursGathering', {
                        conference: t(`arenas.conferences.${myConference.key}`), n: myConference.players, min: data.min_players,
                    })}
                </p>
            )}

            <div className="flex flex-col gap-4 xl:grid xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] xl:items-start" data-testid="conferences-body">
            <div className="flex flex-col gap-4 min-w-0">
            <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70 overflow-x-auto" hidden={data.table.length === 0}>
                <h2 className="font-bold text-amber-200 mb-2">{t('conferences.cup', {season: data.season})}</h2>
                <table className="data-table w-full text-sm" data-testid="conference-cup">
                    <thead>
                        <tr className="text-boxwood/70 text-left">
                            <th>#</th><th>{t('conferences.conference')}</th>
                            <th className="text-right">{t('conferences.score')}</th>
                            <th className="text-right">{t('conferences.arenas')}</th>
                        </tr>
                    </thead>
                    <tbody>
                        {data.table.map((row, index) => (
                            <tr key={row.conference} data-testid={`cup-${row.conference}`}
                                className={me?.conference === row.conference ? 'text-amber-200 font-bold' : ''}>
                                <td>{index + 1}</td>
                                <td>{t(`arenas.conferences.${row.conference}`)}</td>
                                <td className="text-right font-bold">{row.score}</td>
                                <td className="text-right font-mono text-boxwood/80">{row.arenas}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </section>

            <MatchList matches={data.matches ?? []}/>
            </div>

            <section className="bg-acacia p-3 rounded-lg border border-acacia-light/70 flex flex-col gap-2 min-w-0 xl:sticky xl:top-2" data-testid="my-country">
                <h2 className="font-bold text-amber-200">{t('conferences.myCountry')}</h2>
                {!loggedIn || !me ? <GuestNotice text="conferences.loginToChoose" compact/> : (
                    <>
                        <p className="text-sm" data-testid="my-conference">
                            {me.conference
                                ? t('conferences.yours', {conference: t(`arenas.conferences.${me.conference}`)})
                                : t('conferences.noCountry')}
                        </p>
                        {suggestion && (
                            <p className="text-sm flex flex-wrap items-center gap-2" data-testid="country-suggestion">
                                <span>{t('conferences.suggest', {country: countryName(suggestion, language)})}</span>
                                <button type="button" onClick={() => setChoice(suggestion)} data-testid="country-use-suggested"
                                        className="text-amber-400 hover:underline">{t('conferences.useSuggested')}</button>
                            </p>
                        )}
                        <div className="flex flex-wrap items-center gap-2">
                            <select value={choice} onChange={(e) => setChoice(e.target.value)} data-testid="country-select"
                                    aria-label={t('conferences.choose')}
                                    className="field px-2 py-1.5 text-sm min-w-0 w-full sm:w-72">
                                <option value="">{t('conferences.choose')}</option>
                                {countries.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
                            </select>
                            <button type="button" disabled={!choice || choice === me.country} onClick={() => save(choice)}
                                    data-testid="country-save"
                                    className={buttonClasses('primary', 'md')}>
                                {t('conferences.save')}
                            </button>
                            {me.country && (
                                <button type="button" onClick={() => save(null)} data-testid="country-remove"
                                        className="text-sm text-rose-300 hover:underline">{t('conferences.remove')}</button>
                            )}
                        </div>
                        {chosenConference && choice !== me.country && (
                            <p className="text-sm text-boxwood/85" data-testid="country-preview">
                                {t('conferences.willJoin', {conference: t(`arenas.conferences.${chosenConference}`)})}
                            </p>
                        )}
                        <p className="text-xs text-boxwood/70">
                            {t(me.can_change ? 'conferences.changeRule' : 'conferences.changeUsed')}
                        </p>
                        <p className="text-xs text-boxwood/70">{t('conferences.privacy')}</p>
                    </>
                )}
            </section>
            </div>
        </div>
    );
}
