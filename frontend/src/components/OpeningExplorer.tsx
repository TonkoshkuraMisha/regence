// --- FILE: frontend/src/components/OpeningExplorer.tsx ---
// Opening tree (task 16.2): moves from the current position with game statistics (shares of White wins / draws / Black
// wins), the opening name and master games from the archive and the library (a library game leads to the library and is marked
// "in the library" or "with explanations"). Structures and tactical themes of those library games (task 27.5) are links to
// the library search with that mark (/library?structure= / ?theme=). Data is services/openingExplorer.ts (exploreOpening,
// the server response for a list of moves; libraryMarks); the names in the reader's language - i18n/openingNames.ts (task 54.4). Used in "Tools" (/tools), in the game viewer (GameViewer) and in the repertoire section.
// "Lichess players" (task 54.6): when the server answers `people`, a second move table shows what people play in Lichess
// rated games, filtered by one speed and one average-rating band (the choices and band edges come from the server);
// the filter stays while the player moves through the line. Without `people` the block is not shown. PeoplePanel is
// shared with the Chess960 explorer (chess960/Chess960Explorer.tsx, task 54.7).

import {useEffect, useState} from 'react';
import type {ReactNode} from 'react';
import {Link} from 'react-router-dom';
import {BookOpen} from 'lucide-react';
import {renderUiMessage, useI18n} from '../i18n';
import type {UiMessage} from '../i18n';
import {useOpeningName} from '../i18n/openingNames';
import {formatNumber} from '../i18n/format';
import {errorMessage} from '../services/apiErrors';
import {ALL_PEOPLE, bandLabel, exploreOpening, libraryMarks, shares} from '../services/openingExplorer';
import type {ExplorerResult, PeopleFilter, PeopleMove, PeopleResult} from '../services/openingExplorer';
import type {RatingCategory} from '../services/profile';

interface Props {
    /** Moves from the starting position in UCI. */
    moves: string[];
    /** A click on a move plays it (in "Tools"); without a handler the moves are only shown. */
    onPlay?: (uci: string) => void;
}

/**
 * Opening tree block for the position after moves. The request is repeated when the moves change; a stale response is dropped
 * (the alive flag). A segment share below 15% gets no label: it does not fit in the bar.
 */
export function OpeningExplorer({moves, onPlay}: Props) {
    const {t} = useI18n();
    const openingName = useOpeningName();
    const [data, setData] = useState<ExplorerResult | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [people, setPeople] = useState<PeopleFilter>(ALL_PEOPLE);
    const key = moves.join(' ');

    useEffect(() => {
        let alive = true;
        setError(null);
        exploreOpening(key ? key.split(' ') : [], people)
            .then((result) => alive && setData(result))
            .catch((err) => {
                if (!alive) return;
                setData(null);
                setError(errorMessage(err, 'common.networkError'));
            });
        return () => {
            alive = false;
        };
    }, [key, people]);
    const marks = libraryMarks(data?.games ?? []);

    return (
        <section className="bg-black/30 rounded-lg p-3 flex flex-col gap-2 text-sm" data-testid="opening-explorer">
            <h3 className="font-bold text-amber-200 flex items-center gap-1.5"><BookOpen size={16}/> {t('explorer.title')}</h3>
            {error && <p role="alert" className="text-rose-300">{renderUiMessage(error, t)}</p>}
            {data && (
                <>
                    <p className="text-amber-300" data-testid="explorer-opening">
                        {data.opening ? `${data.opening.eco} · ${openingName(data.opening.name)}` : t('explorer.noName')}
                    </p>
                    {data.moves.length === 0 ? (
                        <p className="text-boxwood/70" data-testid="explorer-empty">{t('explorer.noGames')}</p>
                    ) : (
                        <MovesTable moves={data.moves} onPlay={onPlay} testId="explorer-moves"
                                    title={(m) => (m.opening ? openingName(m.opening.name) : undefined)}/>
                    )}
                    {data.people && <PeoplePanel people={data.people} filter={people} onFilter={setPeople} onPlay={onPlay}/>}
                    {data.games.length > 0 && (
                        <div className="flex flex-col gap-0.5" data-testid="explorer-games">
                            <h4 className="text-xs text-boxwood/60">{t('explorer.masterGames')}</h4>
                            {data.games.map((g) => (
                                <Link key={`${g.source}-${g.id}`} to={g.source === 'library' ? `/library/game/${g.id}` : `/game/${g.id}`}
                                      data-testid={`explorer-game-${g.source}-${g.id}`}
                                      className="text-xs hover:underline flex justify-between gap-2">
                                    <span className="truncate">
                                        {g.white} — {g.black}
                                        {g.source === 'library' && (
                                            <span className="ml-1.5 text-amber-300/90 no-underline">
                                                · {t(g.annotated ? 'explorer.withNotes' : 'explorer.inLibrary')}
                                            </span>
                                        )}
                                    </span>
                                    <span className="font-mono text-boxwood/70 shrink-0">{g.result} {g.year}</span>
                                </Link>
                            ))}
                        </div>
                    )}
                    {(marks.structures.length > 0 || marks.themes.length > 0) && (
                        <div className="flex flex-wrap items-center gap-1 text-xs" data-testid="explorer-library-marks">
                            <span className="text-boxwood/60">{t('explorer.libraryMarks')}</span>
                            {marks.structures.map((code) => (
                                <Link key={`s-${code}`} to={`/library?structure=${code}`} data-testid={`explorer-structure-${code}`}
                                      className="px-1.5 rounded bg-amber-900/50 text-amber-200 hover:underline">
                                    {t(`structures.${code}`)}
                                </Link>
                            ))}
                            {marks.themes.map((code) => (
                                <Link key={`t-${code}`} to={`/library?theme=${code}`} data-testid={`explorer-theme-${code}`}
                                      className="px-1.5 rounded bg-emerald-900/50 text-emerald-200 hover:underline">
                                    {t(`themes.${code}.name`)}
                                </Link>
                            ))}
                        </div>
                    )}
                </>
            )}
        </section>
    );
}

interface TableProps<M extends PeopleMove> {
    moves: M[];
    onPlay?: (uci: string) => void;
    testId: string;
    /** Tooltip of a move (the opening it leads to), if any. */
    title?: (move: M) => string | undefined;
}

/** Moves with their game counts and result shares; a click on a move plays it when onPlay is given. */
function MovesTable<M extends PeopleMove>({moves, onPlay, testId, title}: TableProps<M>) {
    const {t, language} = useI18n();
    return (
        <table className="w-full" data-testid={testId}>
            <thead>
                <tr className="text-xs text-boxwood/60 text-left">
                    <th className="font-normal">{t('explorer.move')}</th>
                    <th className="font-normal text-right pr-2">{t('explorer.games')}</th>
                    <th className="font-normal">{t('explorer.results')}</th>
                </tr>
            </thead>
            <tbody>
                {moves.map((m) => {
                    const [white, draw, black] = shares(m);
                    const tip = title?.(m);
                    return (
                        <tr key={m.uci} className="align-middle">
                            <td className="py-0.5">
                                {onPlay
                                    ? <button type="button" onClick={() => onPlay(m.uci)} title={tip}
                                              className="font-mono font-bold text-amber-200 hover:underline">{m.san}</button>
                                    : <span className="font-mono font-bold" title={tip}>{m.san}</span>}
                            </td>
                            <td className="text-right pr-2 font-mono text-boxwood/80">{formatNumber(language, m.games)}</td>
                            <td className="w-1/2">
                                <div className="flex h-3.5 rounded overflow-hidden text-[11px] leading-[14px] font-mono"
                                     aria-label={t('explorer.share', {white, draw, black})}>
                                    <span className="bg-stone-100 text-stone-800 text-center" style={{width: `${white}%`}}>{white >= 15 ? white : ''}</span>
                                    <span className="bg-stone-400 text-stone-900 text-center" style={{width: `${draw}%`}}>{draw >= 15 ? draw : ''}</span>
                                    <span className="bg-stone-800 text-stone-100 text-center" style={{width: `${black}%`}}>{black >= 15 ? black : ''}</span>
                                </div>
                            </td>
                        </tr>
                    );
                })}
            </tbody>
        </table>
    );
}

const ALL = 'all';

interface ChipsProps {
    options: {id: string; label: string}[];
    value: string;
    onChange: (id: string) => void;
    /** Group name for screen readers. */
    label: string;
    testIdPrefix: string;
}

/**
 * One choice of a few, as small pressed buttons: the explorer's side column is narrow, and the tab row (SegmentedControl)
 * broke the five rating bands onto two lines there.
 */
function Chips({options, value, onChange, label, testIdPrefix}: ChipsProps) {
    return (
        <div role="group" aria-label={label} className="inline-flex flex-wrap gap-1">
            {options.map((option) => {
                const pressed = option.id === value;
                return (
                    <button key={option.id} type="button" aria-pressed={pressed} onClick={() => onChange(option.id)}
                            data-testid={`${testIdPrefix}-${option.id}`}
                            className={`px-1.5 py-0.5 rounded border tabular-nums ${pressed
                                ? 'bg-amber-700 border-amber-500 text-amber-50'
                                : 'bg-black/30 border-amber-900/50 text-boxwood/80 hover:text-amber-100'}`}>
                        {option.label}
                    </button>
                );
            })}
        </div>
    );
}

interface PeopleProps {
    people: PeopleResult;
    filter: PeopleFilter;
    onFilter: (filter: PeopleFilter) => void;
    onPlay?: (uci: string) => void;
}

/**
 * What people play (task 54.6): the speed and rating filters over the Lichess moves of the position. Also the body of the
 * Chess960 explorer (chess960/Chess960Explorer.tsx, task 54.7).
 */
export function PeoplePanel({people, filter, onFilter, onPlay}: PeopleProps) {
    const {t, tp, language} = useI18n();
    const speeds = [{id: ALL, label: t('explorer.peopleAll')},
        ...people.speeds.map((speed) => ({id: speed, label: t(`ratingCategory.${speed}`)}))];
    const bands = [{id: ALL, label: t('explorer.peopleAll')},
        ...[...people.band_edges, null].map((_, index) => ({id: String(index), label: bandLabel(people.band_edges, index)}))];
    const row = (label: string, control: ReactNode) => (
        <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs">
            <span className="text-boxwood/60 mr-0.5">{label}</span>{control}
        </div>
    );
    return (
        <div className="flex flex-col gap-1.5 border-t border-amber-900/40 pt-2" data-testid="explorer-people">
            <h4 className="text-xs text-boxwood/60 flex flex-wrap justify-between gap-x-2">
                <span className="text-amber-200 font-bold">{t('explorer.people')}</span>
                <span data-testid="explorer-people-total">{tp('explorer.peopleGames', people.games, {count: formatNumber(language, people.games)})}</span>
            </h4>
            {row(t('explorer.peopleSpeed'), (
                <Chips options={speeds} value={filter.speed ?? ALL} label={t('explorer.peopleSpeed')} testIdPrefix="explorer-people-speed"
                       onChange={(id) => onFilter({...filter, speed: id === ALL ? null : id as RatingCategory})}/>
            ))}
            {row(t('explorer.peopleRating'), (
                <Chips options={bands} value={filter.band === null ? ALL : String(filter.band)} label={t('explorer.peopleRating')}
                       testIdPrefix="explorer-people-band" onChange={(id) => onFilter({...filter, band: id === ALL ? null : Number(id)})}/>
            ))}
            {people.moves.length === 0
                ? <p className="text-boxwood/70" data-testid="explorer-people-empty">{t('explorer.peopleNone')}</p>
                : <MovesTable moves={people.moves} onPlay={onPlay} testId="explorer-people-moves"/>}
            <p className="text-[11px] text-boxwood/50">{t('explorer.peopleSource')}</p>
        </div>
    );
}
