// --- FILE: frontend/src/components/chessboard/CorrespondenceControls.tsx ---
// The controls of a correspondence game (or a simul board) on the main board, where a live game has its own (task
// 48.36): whose move it is or the result, until when the move is due, a draw offer and its answer, resignation, and at
// the end the way to the game in the archive. The buttons look like a live game's (RESIGN_BUTTON, DRAW_BUTTON). The
// component sends nothing: the actions come from useCorrespondenceGame.ts through Chessboard.

import {Link} from 'react-router-dom';
import {Flag, Handshake} from 'lucide-react';
import {hasMessage, renderUiMessage, useI18n} from '../../i18n';
import type {CorrespondenceGameState} from './hooks/useCorrespondenceGame';
import {correspondenceStatus} from './correspondenceGame';
import {DRAW_BUTTON, RESIGN_BUTTON} from './GameControlsPanel';
import {Button} from '../ui';
import {LoadFailed} from '../ui/LoadFailed';
import {confirmAction} from '../../services/confirm';

export function CorrespondenceControls({game}: {game: CorrespondenceGameState}) {
    const {t, date} = useI18n();
    const view = game.view;
    if (!view) {
        return game.loadError
            ? <LoadFailed error={game.loadError} onRetry={game.reload} testId="corr-load-failed"/>
            : <p className="text-sm text-boxwood/80">{t('correspondence.loading')}</p>;
    }
    const status = correspondenceStatus(view, hasMessage);
    const active = view.status === 'active';
    const offeredByMe = view.draw_offer !== null && view.draw_offer === view.my_color;
    const offeredToMe = view.draw_offer !== null && view.my_color !== null && view.draw_offer !== view.my_color;
    return (
        <div className="shrink-0 flex flex-col gap-1.5 text-sm" data-testid="correspondence-controls">
            <p role="status" data-testid="corr-status" className="font-bold text-amber-300">
                {status.key === 'correspondence.result'
                    ? t(status.key, {result: status.result ?? '*', reason: status.reasonKey ? t(status.reasonKey) : ''})
                    : t(status.key)}
            </p>
            {active && view.turn_deadline && (
                <p className="text-boxwood/80">{t('correspondence.deadline', {time: date(view.turn_deadline, 'dayTime')})}</p>
            )}
            {offeredByMe && active && <p className="text-sky-300">{t('correspondence.drawOffered')}</p>}
            {offeredToMe && active && (
                <div className="flex flex-wrap items-center gap-2" data-testid="corr-draw-offer">
                    <span className="text-sky-300">{t('correspondence.drawOfferedToYou')}</span>
                    <Button size="sm" variant="primary" disabled={game.busy} onClick={game.offerDraw}>
                        {t('correspondence.acceptDraw')}
                    </Button>
                    <Button size="sm" disabled={game.busy} onClick={game.declineDraw}>{t('correspondence.declineDraw')}</Button>
                </div>
            )}
            {active && view.my_color !== null && (
                <div className="grid grid-cols-2 gap-2">
                    <button type="button" className={RESIGN_BUTTON} disabled={game.busy} data-testid="corr-resign"
                            onClick={() => void confirmAction(t('controls.resignConfirm')).then((yes) => yes && game.resign())}>
                        <Flag size={15}/> {t('correspondence.resign')}
                    </button>
                    <button type="button" className={DRAW_BUTTON} disabled={game.busy || view.draw_offer !== null}
                            data-testid="corr-offer-draw" onClick={game.offerDraw}>
                        <Handshake size={15}/> {t('correspondence.offerDraw')}
                    </button>
                </div>
            )}
            {view.game_id !== null && (
                <Link to={`/game/${view.game_id}`} className="text-amber-300 hover:text-amber-200" data-testid="corr-archive">
                    {t('correspondence.toArchive')}
                </Link>
            )}
            {game.error && <p role="alert" className="text-rose-300">{renderUiMessage(game.error, t)}</p>}
            {game.loadError && <LoadFailed error={game.loadError} onRetry={game.reload} testId="corr-load-failed"/>}
        </div>
    );
}
