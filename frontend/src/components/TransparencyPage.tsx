// --- FILE: frontend/src/components/TransparencyPage.tsx ---
// "How we measure bot strength" and open data (task 24.3): the calibration methodology, a "declared / measured +/-95%" table
// for each bot, run logs as they are (the newest RUNS_SHOWN first, the rest behind "Show all"), export of one's own games to PGN and a description of the read-only open API.
// Data is services/botCatalog.ts (bot strengths) and services/transparency.ts (calibration runs, the tuning log,
// the public API description, PGN export). The OpenAPI document of the open API (task 38.2) is a link in that list.
// The page is visible without sign-in; export only when signed in. Route is App.tsx.
// The last section is the public moderation report (task 36.5, DSA): social/ModerationTransparency.tsx.

import {useEffect, useState} from 'react';
import {Link} from 'react-router-dom';
import {Download, FileText, Scale} from 'lucide-react';
import {hasMessage, renderUiMessage, useI18n} from '../i18n';
import type {MessageKey, UiMessage} from '../i18n';
import {errorMessage} from '../services/apiErrors';
import {getToken} from '../services/authToken';
import {fetchBotCatalog} from '../services/botCatalog';
import {ModerationTransparency} from './social/ModerationTransparency';
import type {BotStrength} from '../services/botCatalog';
import {downloadMyGamesPgn, runUrl, transparencyApi} from '../services/transparency';
import type {CalibrationMeta, CalibrationRun, PublicApiInfo, TuningLog} from '../services/transparency';
import {showFailure} from '../services/failures';
import {API_BASE_URL} from '../config/api';
import {buttonClasses} from './ui/Button';
import {GuestNotice} from './GuestNotice';

/** Strength table row: a catalog bot and a name catalog key (for archetypes the key with the archetype: prefix). */
interface Row extends BotStrength {
    key: string;
    nameKey: string;
}

// Shared section and heading classes.
const sectionClass = 'bg-acacia p-4 rounded-lg border border-acacia-light/70 flex flex-col gap-3';
const headingClass = 'text-lg font-bold text-amber-200 flex items-center gap-2';
// Calibration methodology steps; texts are transparency.method.<step>.
const METHOD_STEPS = ['anchors', 'pairs', 'fit', 'scale'] as const;
/**
 * Match logs shown before "Show all" (visual pass, step 23): the newest few - the list is the server's, newest first -
 * so the moderation report and the open data below are not pushed down by twenty log rows on a phone.
 */
export const RUNS_SHOWN = 6;
// Explanation of an API address by its last part; an address unknown to the client is shown without an explanation.
const ENDPOINT_NOTES: [RegExp, string][] = [
    [/\/public$/, 'index'], [/\/players\/\{username\}$/, 'player'], [/\/games\.pgn$/, 'playerPgn'],
    [/\/players\/\{username\}\/games$/, 'playerGames'], [/\/rating-history$/, 'ratingHistory'],
    [/\/games\/\{id\}\.pgn$/, 'gamePgn'], [/\/games\/\{id\}$/, 'game'], [/\/leaderboard$/, 'leaderboard'], [/\/bots$/, 'bots'],
    [/\/openapi\.json$/, 'openapi'],
];
// An address without parameters can be opened as is: the OpenAPI description (task 38.2) is a link, the rest are templates.
const isOpenable = (endpoint: string) => endpoint.endsWith('/openapi.json');

/** Bot name in the current language; if there is no translation, the key. */
function botName(row: Row, t: (key: MessageKey) => string): string {
    return hasMessage(row.nameKey) ? t(row.nameKey as MessageKey) : row.key;
}

/** Transparency page; username is needed only for the game export file name. */
export function TransparencyPage({username = null}: { username?: string | null }) {
    const {t, date} = useI18n();
    const [rows, setRows] = useState<Row[]>([]);
    const [meta, setMeta] = useState<CalibrationMeta | null>(null);
    const [runs, setRuns] = useState<CalibrationRun[]>([]);
    const [api, setApi] = useState<PublicApiInfo | null>(null);
    const [tuning, setTuning] = useState<TuningLog | null>(null);
    const [openRun, setOpenRun] = useState<{ name: string; text: string } | null>(null);
    const [allRuns, setAllRuns] = useState(false);
    const [error, setError] = useState<UiMessage | null>(null);
    const [exportNote, setExportNote] = useState<UiMessage | null>(null);
    const [busy, setBusy] = useState(false);
    const logged = Boolean(getToken());

    useEffect(() => {
        fetchBotCatalog().then((catalog) => {
            setRows([
                ...catalog.historical.map((bot) => ({...bot, key: bot.id, nameKey: `bots.profiles.${bot.id}.name`})),
                ...catalog.archetypes.map((bot) => ({...bot, key: `archetype:${bot.id}`, nameKey: `archetypes.${bot.id}.name`})),
            ].sort((a, b) => b.rating - a.rating));
        }).catch((err) => setError(errorMessage(err, 'common.networkError')));
        transparencyApi.runs().then((body) => {
            setMeta(body.calibration);
            setRuns(body.runs);
        }).catch(showFailure('common.networkError'));
        transparencyApi.publicApi().then(setApi).catch(showFailure('common.networkError'));
        transparencyApi.tuningLog().then(setTuning).catch(showFailure('common.networkError'));
    }, []);

    const showRun = async (name: string) => {
        if (openRun?.name === name) {
            setOpenRun(null);
            return;
        }
        try {
            setOpenRun({name, text: await transparencyApi.runText(name)});
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };

    const exportGames = async () => {
        setBusy(true);
        setExportNote(null);
        try {
            const count = await downloadMyGamesPgn(username);
            setExportNote(count ? {key: 'transparency.exportDone', params: {count}} : {key: 'transparency.exportEmpty'});
        } catch (err) {
            setExportNote(errorMessage(err, 'settings.exportFailed'));
        } finally {
            setBusy(false);
        }
    };

    const measured = rows.filter((row) => row.measured).length;
    return (
        <div className="w-full max-w-4xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light select-text" data-testid="transparency-page">
            <header className="flex flex-col gap-1">
                <h1 className="text-2xl font-bold text-amber-200 flex items-center gap-2">
                    <Scale className="text-amber-400"/> {t('transparency.title')}
                </h1>
                <p className="text-sm text-boxwood/85">{t('transparency.intro')}</p>
            </header>
            {error && <p role="alert" className="text-rose-300 text-sm">{renderUiMessage(error, t)}</p>}

            <section className={sectionClass}>
                <h2 className={headingClass}>{t('transparency.methodTitle')}</h2>
                <ol className="list-decimal pl-5 flex flex-col gap-1.5 text-sm">
                    {METHOD_STEPS.map((step) => (
                        <li key={step}>{t(`transparency.method.${step}`, {
                            anchors: (meta?.anchors ?? []).join(', ') || '—', seconds: meta?.anchor_movetime_s ?? 1,
                        })}</li>
                    ))}
                </ol>
                <p className="text-sm text-boxwood/85">{t('transparency.measuredVsDeclared')}</p>
                <p className="text-sm text-boxwood/85" data-testid="transparency-memory">{t('transparency.memory')}</p>
            </section>

            <section className={sectionClass} data-testid="transparency-results">
                <h2 className={headingClass}>{t('transparency.resultsTitle')}</h2>
                {meta && (
                    <p className="text-sm text-boxwood/85" data-testid="transparency-meta">
                        {t('transparency.lastRun', {
                            date: date(meta.date, 'date'),
                            games: meta.games, measured, total: rows.length,
                        })}
                    </p>
                )}
                <div className="overflow-x-auto">
                    <table className="data-table w-full text-sm">
                        <thead>
                            <tr className="text-left text-boxwood/75 border-b border-amber-900/50">
                                <th className="py-1 pr-3 font-normal">{t('transparency.col.bot')}</th>
                                <th className="py-1 pr-3 font-normal">{t('transparency.col.declared')}</th>
                                <th className="py-1 pr-3 font-normal">{t('transparency.col.measured')}</th>
                                <th className="py-1 pr-3 font-normal">{t('transparency.col.games')}</th>
                                <th className="py-1 pr-3 font-normal">{t('transparency.col.live')}</th>
                                <th className="py-1 font-normal">{t('transparency.col.status')}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((row) => (
                                <tr key={row.key} className="border-b border-amber-900/20" data-testid={`strength-${row.key}`}>
                                    <td className="py-1 pr-3">{botName(row, t)}</td>
                                    <td className="py-1 pr-3 font-mono">{row.declared_rating}</td>
                                    <td className="py-1 pr-3 font-mono">
                                        {row.measured ? `${row.rating}${row.ci95 ? ` ±${row.ci95}` : ''}` : '—'}
                                    </td>
                                    <td className="py-1 pr-3 font-mono">{row.measured ? row.games : '—'}</td>
                                    <td className="py-1 pr-3 font-mono" data-testid={`live-${row.key}`}>
                                        {row.live ? t('transparency.liveValue', {rating: row.live.rating, games: row.live.games}) : '—'}
                                        {row.live?.offset ? (
                                            <span className="block text-[12px] text-amber-300">
                                                {t('transparency.offset', {offset: row.live.offset > 0 ? `+${row.live.offset}` : row.live.offset})}
                                            </span>
                                        ) : null}
                                    </td>
                                    <td className="py-1">
                                        <span className={`px-1.5 py-0.5 rounded text-xs border whitespace-nowrap ${row.measured
                                            ? 'bg-emerald-950 text-emerald-300 border-emerald-700/60'
                                            : 'bg-black/30 text-boxwood/80 border-amber-900/50'}`}>
                                            {t(row.measured ? 'transparency.measured' : 'transparency.declared')}
                                        </span>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            </section>

            <section className={sectionClass} data-testid="transparency-tuning">
                <h2 className={headingClass}>{t('transparency.tuningTitle')}</h2>
                <p className="text-sm text-boxwood/85">
                    {t('transparency.tuningIntro', {games: tuning?.rules.games ?? 20, drift: tuning?.rules.drift ?? 75})}
                </p>
                {tuning && tuning.entries.length === 0 && (
                    <p className="text-sm text-boxwood/70" data-testid="tuning-empty">{t('transparency.tuningEmpty')}</p>
                )}
                {tuning && tuning.entries.length > 0 && (
                    <div className="overflow-x-auto">
                        <table className="data-table data-table-stack w-full text-sm" data-testid="tuning-table">
                            <thead>
                                <tr className="text-left text-boxwood/75 border-b border-amber-900/50">
                                    <th className="py-1 pr-3 font-normal">{t('transparency.tuningCol.date')}</th>
                                    <th className="py-1 pr-3 font-normal">{t('transparency.col.bot')}</th>
                                    <th className="py-1 pr-3 font-normal">{t('transparency.tuningCol.measured')}</th>
                                    <th className="py-1 pr-3 font-normal">{t('transparency.tuningCol.randomness')}</th>
                                    <th className="py-1 font-normal">{t('transparency.tuningCol.guard')}</th>
                                </tr>
                            </thead>
                            <tbody>
                                {tuning.entries.map((entry, index) => {
                                    const id = entry.key.replace(/^archetype:/, '');
                                    const nameKey = `archetypes.${id}.name`;
                                    return (
                                        <tr key={`${entry.key}-${index}`} className="border-b border-amber-900/20" data-testid={`tuning-${entry.key}`}>
                                            <td className="py-1 pr-3 whitespace-nowrap">
                                                {entry.created_at ? date(entry.created_at, 'date') : '—'}
                                            </td>
                                            <td className="py-1 pr-3 max-sm:text-right max-sm:font-semibold">
                                                {hasMessage(nameKey) ? t(nameKey as MessageKey) : id}
                                            </td>
                                            <td className="py-1 pr-3 font-mono stack-wide" data-label={t('transparency.tuningCol.measured')}>
                                                {t('transparency.tuningMeasured', {measured: entry.measured, target: entry.target, games: entry.games})}
                                            </td>
                                            <td className="py-1 pr-3 font-mono" data-label={t('transparency.tuningCol.randomness')}>
                                                <span className="whitespace-nowrap">{entry.randomness[0]} → {entry.randomness[1]}</span>
                                            </td>
                                            <td className="py-1 font-mono max-sm:text-right" data-label={t('transparency.tuningCol.guard')}>
                                                <span className="whitespace-nowrap">{entry.blunder_guard_cp[0]} → {entry.blunder_guard_cp[1]}</span>
                                            </td>
                                        </tr>
                                    );
                                })}
                            </tbody>
                        </table>
                    </div>
                )}
            </section>

            <section className={sectionClass} data-testid="transparency-runs">
                <h2 className={headingClass}><FileText size={18} className="text-amber-400"/> {t('transparency.runsTitle')}</h2>
                <p className="text-sm text-boxwood/85">{t('transparency.runsNote')}</p>
                <ul className="flex flex-col gap-1 text-sm">
                    {(allRuns ? runs : runs.slice(0, RUNS_SHOWN)).map((run) => (
                        <li key={run.name} className="flex flex-col gap-1">
                            <span className="flex flex-wrap items-center justify-between gap-2 bg-black/30 rounded px-3 py-1.5">
                                <span className="font-mono break-all">{run.name}</span>
                                <span className="flex items-center gap-3 shrink-0">
                                    <span className="text-xs text-boxwood/70">{t('transparency.sizeKb', {kb: Math.max(1, Math.round(run.size / 1024))})}</span>
                                    {run.kind === 'log' && (
                                        <button type="button" onClick={() => void showRun(run.name)} data-testid={`run-show-${run.name}`}
                                                aria-expanded={openRun?.name === run.name}
                                                className="text-amber-300 hover:underline cursor-pointer">
                                            {t(openRun?.name === run.name ? 'transparency.hide' : 'transparency.show')}
                                        </button>
                                    )}
                                    <a href={runUrl(run.name)} download={run.name} className="text-amber-300 hover:underline">
                                        {t('transparency.download')}
                                    </a>
                                </span>
                            </span>
                            {openRun?.name === run.name && (
                                <pre className="max-h-80 overflow-auto bg-black/50 rounded p-2 text-xs whitespace-pre-wrap" data-testid="run-text">
                                    {openRun.text}
                                </pre>
                            )}
                        </li>
                    ))}
                </ul>
                {!allRuns && runs.length > RUNS_SHOWN && (
                    <button type="button" onClick={() => setAllRuns(true)} data-testid="runs-more"
                            className={buttonClasses('secondary', 'md', 'self-start')}>
                        {t('transparency.showAllRuns', {n: runs.length})}
                    </button>
                )}
            </section>

            <section className={sectionClass} data-testid="transparency-moderation">
                <h2 className={headingClass}>{t('moderation.transparency.title')}</h2>
                <ModerationTransparency/>
            </section>

            <section className={sectionClass} data-testid="transparency-data">
                <h2 className={headingClass}><Download size={18} className="text-amber-400"/> {t('transparency.dataTitle')}</h2>
                <p className="text-sm">{t('transparency.exportNote')}</p>
                {logged ? (
                    <button type="button" onClick={() => void exportGames()} disabled={busy} data-testid="transparency-export"
                            className={buttonClasses('primary', 'md', 'self-start flex')}>
                        <Download size={15}/> {t('settings.exportGames')}
                    </button>
                ) : (
                    <GuestNotice text="transparency.exportLogin" compact/>
                )}
                {exportNote && <p className="text-sm text-amber-200" role="status" data-testid="transparency-export-note">{renderUiMessage(exportNote, t)}</p>}
                {logged && <p className="text-xs text-boxwood/75">{t('transparency.allData')} <Link to="/settings" className="underline hover:text-amber-300">{t('settings.myData')}</Link></p>}

                <h3 className="font-bold text-amber-300 mt-2">{t('transparency.apiTitle')}</h3>
                <p className="text-sm">{t('transparency.apiNote')}</p>
                {api && (
                    <>
                        <p className="text-sm text-boxwood/85" data-testid="transparency-api-limit">
                            {t('transparency.apiLimit', {requests: api.rate_limit.requests, seconds: api.rate_limit.window_s})}
                        </p>
                        <ul className="flex flex-col gap-1 text-sm">
                            {api.endpoints.map((endpoint) => {
                                const note = ENDPOINT_NOTES.find(([pattern]) => pattern.test(endpoint))?.[1];
                                return (
                                    <li key={endpoint} className="flex flex-col sm:flex-row sm:gap-3">
                                        {isOpenable(endpoint) ? (
                                            <a href={`${API_BASE_URL}${endpoint}`} target="_blank" rel="noreferrer"
                                               className="font-mono text-amber-200 break-all underline hover:text-amber-300"
                                               data-testid="transparency-openapi">GET {endpoint}</a>
                                        ) : (
                                            <code className="font-mono text-amber-200 break-all">GET {endpoint}</code>
                                        )}
                                        {note && <span className="text-boxwood/80">{t(`transparency.endpoints.${note}` as MessageKey)}</span>}
                                    </li>
                                );
                            })}
                        </ul>
                    </>
                )}
            </section>
        </div>
    );
}
