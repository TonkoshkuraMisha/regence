// --- FILE: frontend/src/components/chess960/Chess960Explorer.tsx ---
// The Chess960 explorer (task 54.7): what Lichess players played from a position of a Fischer random game, with the same
// speed and average-rating filters as the opening explorer's "Lichess players" block (PeoplePanel, shared). Data:
// services/openingExplorer.ts exploreChess960 - POST /analysis/chess960-explorer with the setup number and the moves played
// from it (the server's Chess960 UCI, as the archive record gives them); the server reads its aggregate of Lichess
// Chess960 games (PEOPLE960_STATS_PATH). Without that aggregate the server answers `people: null` and the block is not
// shown. A refusal (fair play during one's own game with a person) is shown as the opening explorer shows it.
// Used in the Chess960 game viewer (Chess960Archive.tsx). A stale answer is dropped (the alive flag); the filter stays
// while the player steps through the game.

import {useEffect, useState} from 'react';
import {BookOpen} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {ALL_PEOPLE, exploreChess960} from '../../services/openingExplorer';
import type {Chess960ExplorerResult, PeopleFilter} from '../../services/openingExplorer';
import {PeoplePanel} from '../OpeningExplorer';

interface Props {
    /** The starting setup (0-959). */
    number: number;
    /** Moves from the setup in the server's Chess960 UCI (castling as "the king takes its own rook"). */
    moves: string[];
}

/** The Chess960 explorer block for the position after `moves` from setup `number`. */
export function Chess960Explorer({number, moves}: Props) {
    const {t} = useI18n();
    const [data, setData] = useState<Chess960ExplorerResult | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [people, setPeople] = useState<PeopleFilter>(ALL_PEOPLE);
    const key = moves.join(' ');

    useEffect(() => {
        let alive = true;
        setError(null);
        exploreChess960(number, key ? key.split(' ') : [], people)
            .then((result) => alive && setData(result))
            .catch((err) => {
                if (!alive) return;
                setData(null);
                setError(errorMessage(err, 'common.networkError'));
            });
        return () => {
            alive = false;
        };
    }, [number, key, people]);

    if (!error && !data?.people) return null;
    return (
        <section className="bg-black/30 rounded-lg p-3 flex flex-col gap-2 text-sm" data-testid="chess960-explorer">
            <h3 className="font-bold text-amber-200 flex items-center gap-1.5">
                <BookOpen size={16}/> {t('chess960.archive.explorer', {number})}
            </h3>
            {error && <p role="alert" className="text-rose-300">{renderUiMessage(error, t)}</p>}
            {data?.people && <PeoplePanel people={data.people} filter={people} onFilter={setPeople}/>}
        </section>
    );
}
