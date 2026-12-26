// --- FILE: frontend/src/components/chessboard/CorrespondenceSide.tsx ---
// The left column of the main board while a correspondence game (or a simul board) is on it, in place of the game hall
// (task 48.36): who plays whom, the days per move or "a simul board", and the way back - to the player's correspondence
// page or to the simul. The simul's other boards go under it (SimulBoards, task 48.36, step 2).

import type {ReactNode} from 'react';
import {Link} from 'react-router-dom';
import {Mail} from 'lucide-react';
import {useI18n} from '../../i18n';
import type {CorrespondenceGame} from '../../services/correspondence';

export function CorrespondenceSide({view, children}: {view: CorrespondenceGame | null; children?: ReactNode}) {
    const {t} = useI18n();
    return (
        <div className="flex flex-col gap-2 min-h-0" data-testid="correspondence-side">
            {view && (
                <div className="flex flex-col gap-1">
                    <h1 className="flex items-center gap-2 font-bold text-amber-400">
                        <Mail size={18}/>
                        {t('correspondence.gameTitle', {white: view.white.username ?? '?', black: view.black.username ?? '?'})}
                    </h1>
                    <p className="text-xs text-boxwood/80">
                        {view.days_per_move === null ? t('simuls.boardOf') : t('correspondence.daysOption', {days: view.days_per_move})}
                    </p>
                    {view.simul_id
                        ? <Link to={`/simuls/${view.simul_id}`} className="text-amber-300 hover:text-amber-200 text-sm">{t('simuls.back')}</Link>
                        : <Link to="/correspondence" className="text-amber-300 hover:text-amber-200 text-sm">{t('correspondence.back')}</Link>}
                </div>
            )}
            {children}
        </div>
    );
}
