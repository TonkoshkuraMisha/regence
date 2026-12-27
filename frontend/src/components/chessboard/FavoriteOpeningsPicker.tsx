// --- FILE: frontend/src/components/chessboard/FavoriteOpeningsPicker.tsx ---
// Favourite openings of a workshop opponent (task 21.2): up to three for White and for Black from the open openings table. The bot
// plays their moves while the position is in the line; once the opponent deviates, the engine with character takes over. An opening is stored in
// the opponent config not by name but by position (EPD); names and search by name or ECO code come from GET /bots/openings
// (the server openings table, src/services/data/openings.tsv). The server sends the table's English names; they show in the
// reader's language through i18n/openingNames.ts (task 54.4). Search by name goes by the English name or the ECO code.

import {useEffect, useState} from 'react';
import {X} from 'lucide-react';
import {useI18n} from '../../i18n';
import {fetchOpenings, MAX_FAVORITE_OPENINGS} from '../../services/personalities';
import type {OpeningEntry} from '../../services/personalities';
import {quietFailure} from '../../services/failures';
import {LoadFailed, loadFailure, useRetry} from '../ui/LoadFailed';
import type {UiMessage} from '../../i18n';
import {useOpeningName} from '../../i18n/openingNames';

type Side = 'white' | 'black';

interface Props {
    white: string[];
    black: string[];
    onChange: (side: Side, epds: string[]) => void;
}

/** Names of the chosen openings by their positions (a shared per-session cache, lives until the page reloads). */
const names = new Map<string, OpeningEntry>();

/**
 * Opening names by position: missing ones are fetched in one request GET /bots/openings?epd=..., after the response
 * the component re-renders. Returns the shared cache: until the response arrives there is no entry for the position in it.
 */
export function useOpeningNames(epds: string[]): Map<string, OpeningEntry> {
    // The counter is needed only to re-render the component once the cache has been filled.
    const [, setVersion] = useState(0);
    const missing = epds.filter((epd) => !names.has(epd));
    const key = missing.join('|');
    useEffect(() => {
        if (!key) return;
        let alive = true;
        fetchOpenings({epds: key.split('|')}).then((found) => {
            for (const entry of found) names.set(entry.epd, entry);
            if (alive) setVersion((v) => v + 1);
        }).catch(quietFailure('opening names'));
        return () => {
            alive = false;
        };
    }, [key]);
    return names;
}

function SidePicker({side, value, onChange}: { side: Side; value: string[]; onChange: (epds: string[]) => void }) {
    const {t} = useI18n();
    const [query, setQuery] = useState('');
    const [results, setResults] = useState<OpeningEntry[]>([]);
    // A failed search says so (task 48.12) - an empty list would read as "no such opening".
    const [searchError, setSearchError] = useState<UiMessage | null>(null);
    const [attempt, retry] = useRetry();
    const known = useOpeningNames(value);
    const openingName = useOpeningName();
    const full = value.length >= MAX_FAVORITE_OPENINGS;

    // Search by name: from two characters, with a 250 ms pause after typing (not a request per letter), up to 8 rows.
    useEffect(() => {
        const text = query.trim();
        setSearchError(null);
        if (text.length < 2 || full) {
            setResults([]);
            return;
        }
        let alive = true;
        const timer = setTimeout(() => {
            fetchOpenings({q: text}).then((found) => {
                for (const entry of found) names.set(entry.epd, entry);
                if (alive) setResults(found.slice(0, 8));
            }).catch((err) => {
                if (!alive) return;
                setResults([]);
                setSearchError(loadFailure(err));
            });
        }, 250);
        return () => {
            alive = false;
            clearTimeout(timer);
        };
    }, [query, full, attempt]);

    const add = (entry: OpeningEntry) => {
        if (value.includes(entry.epd) || full) return;
        onChange([...value, entry.epd]);
        setQuery('');
        setResults([]);
    };

    return (
        <div className="flex flex-col gap-1" data-testid={`openings-${side}`}>
            <span className="text-amber-200 font-semibold">{t(side === 'white' ? 'workshop.openings.white' : 'workshop.openings.black')}</span>
            <div className="flex flex-wrap gap-1">
                {value.map((epd) => (
                    <span key={epd} className="flex items-center gap-1 px-1.5 py-0.5 rounded bg-amber-900/50 border border-amber-700/50 max-w-full">
                        <span className="truncate" title={openingName(known.get(epd)?.name ?? '')}>
                            {known.get(epd) ? `${known.get(epd)!.eco} ${openingName(known.get(epd)!.name)}` : '…'}
                        </span>
                        <button type="button" onClick={() => onChange(value.filter((v) => v !== epd))}
                                aria-label={t('workshop.openings.remove', {name: openingName(known.get(epd)?.name ?? '')})}
                                className="shrink-0 hover:text-red-300 cursor-pointer"><X size={11}/></button>
                    </span>
                ))}
                {value.length === 0 && <span className="text-boxwood/60">{t('workshop.openings.none')}</span>}
            </div>
            {!full && (
                <input value={query} onChange={(e) => setQuery(e.target.value)} maxLength={60}
                       placeholder={t('workshop.openings.search')} aria-label={t('workshop.openings.search')}
                       data-testid={`openings-search-${side}`}
                       className="px-2 py-1 rounded bg-black/50 border border-amber-800/60 text-boxwood-light"/>
            )}
            {searchError && <LoadFailed error={searchError} onRetry={retry} testId={`openings-search-failed-${side}`}/>}
            {results.length > 0 && (
                <ul className="flex flex-col bg-black/50 rounded border border-amber-900/50 max-h-40 overflow-y-auto">
                    {results.map((entry) => (
                        <li key={entry.epd}>
                            <button type="button" onClick={() => add(entry)} data-testid={`opening-option-${side}`}
                                    disabled={value.includes(entry.epd)}
                                    className="w-full text-left px-2 py-0.5 hover:bg-amber-900/40 disabled:opacity-40 cursor-pointer">
                                <span className="font-mono text-amber-300/80">{entry.eco}</span> {openingName(entry.name)}
                            </button>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}

/** Choice of favourite openings for White and for Black; onChange gives the side and the new list of positions (EPD). */
export function FavoriteOpeningsPicker({white, black, onChange}: Props) {
    const {t} = useI18n();
    return (
        <div className="flex flex-col gap-1.5" data-testid="favorite-openings">
            <p className="text-[11px] text-boxwood/60 leading-tight">{t('workshop.openings.hint')}</p>
            <SidePicker side="white" value={white} onChange={(epds) => onChange('white', epds)}/>
            <SidePicker side="black" value={black} onChange={(epds) => onChange('black', epds)}/>
        </div>
    );
}

/** Line with the opponent's openings for the card: "♔ Ruy Lopez · ♚ Sicilian Defense" (without the ECO code; that is in the picker). */
export function OpeningsLine({white = [], black = []}: { white?: string[]; black?: string[] }) {
    const known = useOpeningNames([...white, ...black]);
    const openingName = useOpeningName();
    if (white.length + black.length === 0) return null;
    const label = (epd: string) => (known.has(epd) ? openingName(known.get(epd)!.name) : '…');
    const parts = [...white.map((epd) => `♔ ${label(epd)}`), ...black.map((epd) => `♚ ${label(epd)}`)];
    return <span className="block text-[11px] text-boxwood/70 truncate" data-testid="openings-line">{parts.join(' · ')}</span>;
}
