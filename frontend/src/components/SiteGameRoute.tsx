// --- FILE: frontend/src/components/SiteGameRoute.tsx ---
// The route /game/:gameId of a site game (task 35.14b, owner decision 7.7): the link may carry the old numeric id or
// the new random public one. The route asks the server which game it is (GET /profile/games/ref/:ref), shows the public
// id in the address bar - so a copied link is never a sequential number - and hands the game viewer the numeric id it
// loads by. If the server cannot answer, the viewer gets the link's id as it is and shows its own error.

import {useEffect, useState} from 'react';
import {useLocation, useNavigate, useParams} from 'react-router-dom';
import GameViewer from './GameViewer';
import {profileApi} from '../services/profile';
import {quietFailure} from '../services/failures';

export function SiteGameRoute() {
    const {gameId: ref = ''} = useParams<{ gameId: string }>();
    const navigate = useNavigate();
    const location = useLocation();
    const [game, setGame] = useState<{ id: number; public_id: string | null } | null>(null);
    const [failed, setFailed] = useState(false);

    useEffect(() => {
        if (game && (String(game.id) === ref || game.public_id === ref)) {
            if (game.public_id && game.public_id !== ref) navigate(`/game/${game.public_id}`, {replace: true, state: location.state});
            return;
        }
        setFailed(false);
        profileApi.gameRef(ref).then((found) => {
            setGame(found);
            if (found.public_id && found.public_id !== ref) {
                navigate(`/game/${found.public_id}`, {replace: true, state: location.state});
            }
        }).catch((err) => {
            quietFailure('game link')(err);
            setFailed(true);
        });
    }, [ref]); // eslint-disable-line react-hooks/exhaustive-deps -- resolves once per link

    if (failed) return <GameViewer gameId={ref}/>;
    if (!game) return null;
    return <GameViewer key={game.id} gameId={String(game.id)}/>;
}
