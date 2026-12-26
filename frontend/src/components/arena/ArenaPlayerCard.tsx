// --- FILE: frontend/src/components/arena/ArenaPlayerCard.tsx ---
// A player's card in an arena (task 48.34, owner request 26.12.2026): a click on a name in the table opens a window with
// that player's games in this tournament, oldest first - the opponent with their arena rating, the colour, the result (1,
// ½, 0, or "playing" for a game in progress) and the points the game brought. A finished game opens its page (/game/{id}).
// The games come from GET /arenas/{id}/players/{name} (src/services/arena_live.py), read each time the card opens; a
// child the viewer may not see is "Hidden player" there as in the table.
import {useEffect, useState} from 'react';
import {Link} from 'react-router-dom';
import {useI18n} from '../../i18n';
import {arenasApi} from '../../services/arenas';
import type {ArenaPlayerGame} from '../../services/arenas';
import {playerLabel} from '../PlayerNameLink';
import {BotMark} from '../PlayerMarks';
import {Modal} from '../ui/Modal';

/** The result column's mark of each outcome (the score line of the table draws the points, this the result). */
const RESULT_MARK = {win: '1', draw: '½', loss: '0'} as const;

interface ArenaPlayerCardProps {
    arenaId: number;
    /** The player whose card is open; null - closed. */
    username: string | null;
    onClose: () => void;
}

/** The window with one player's games in this arena. */
export function ArenaPlayerCard({arenaId, username, onClose}: ArenaPlayerCardProps) {
    const {t} = useI18n();
    const [games, setGames] = useState<ArenaPlayerGame[] | null>(null);
    const [failed, setFailed] = useState(false);

    useEffect(() => {
        if (username === null) return undefined;
        let current = true;
        setGames(null);
        setFailed(false);
        arenasApi.playerGames(arenaId, username).then((answer) => {
            if (current) setGames(answer.games);
        }).catch(() => {
            if (current) setFailed(true);
        });
        return () => {
            current = false;
        };
    }, [arenaId, username]);

    return (
        <Modal open={username !== null} onClose={onClose} title={t('arenas.playerCard.title', {name: username ?? ''})}
            testId="arena-player-card">
            {failed && <p className="text-sm text-boxwood/80">{t('arenas.playerCard.failed')}</p>}
            {games !== null && games.length === 0 && <p className="text-sm text-boxwood/80">{t('arenas.playerCard.none')}</p>}
            {games !== null && games.length > 0 && (
                <table className="data-table w-full text-sm" data-testid="arena-player-games">
                    <thead>
                        <tr className="text-boxwood/70 text-left">
                            <th>#</th>
                            <th>{t('arenas.playerCard.opponent')}</th>
                            <th className="text-center">{t('arenas.playerCard.colour')}</th>
                            <th className="text-center">{t('arenas.playerCard.result')}</th>
                            <th className="text-right">{t('arenas.playerCard.points')}</th>
                        </tr>
                    </thead>
                    <tbody>
                        {games.map((game, index) => (
                            <tr key={game.game_id} data-testid="arena-player-game">
                                <td className="text-boxwood/60">{index + 1}</td>
                                <td>
                                    {playerLabel(game.opponent.username, t)}
                                    {game.opponent.bot && <> <BotMark size={12} label={t('common.botMark')}/></>}
                                    {game.opponent.rating !== null && <span className="text-xs text-boxwood/60"> {game.opponent.rating}</span>}
                                </td>
                                <td className="text-center">
                                    <span aria-label={t(game.color === 'white' ? 'common.white' : 'common.black')}
                                        title={t(game.color === 'white' ? 'common.white' : 'common.black')}>
                                        {game.color === 'white' ? '○' : '●'}
                                    </span>
                                </td>
                                <td className="text-center">
                                    {game.outcome === null
                                        ? <span className="text-amber-300">{t('arenas.playerCard.playing')}</span>
                                        : <Link to={`/game/${game.game_id}`} className="text-amber-400 hover:underline"
                                            title={t('arenas.playerCard.game')}>{RESULT_MARK[game.outcome]}</Link>}
                                </td>
                                <td className="text-right font-semibold">
                                    {game.points ?? '–'}{game.berserk && <span title={t('arenas.podium.berserk')}> ⚔</span>}
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            )}
        </Modal>
    );
}
