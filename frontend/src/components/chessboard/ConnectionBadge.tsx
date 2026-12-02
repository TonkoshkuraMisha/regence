// --- FILE: frontend/src/components/chessboard/ConnectionBadge.tsx ---
// The connection state during a game (task 36.7, standard section 8 "Reconnect UX: a visible connection state"): when
// the game socket loses the server, a badge over the top of the board says so - "reconnecting" or "no network, your
// moves will be sent when it is back" (queued moves are flushed on reconnect, services/gameSocket.ts). It floats over
// the board, so nothing around the board moves when it appears; it is a polite live region, so a screen reader hears
// it too. The state comes from gameSocket (the local event connection_state); shown only while a live game or a
// spectated game is on screen (the caller decides with `active`).

import {useEffect, useState} from 'react';
import {WifiOff} from 'lucide-react';
import {useI18n} from '../../i18n';
import {gameSocket} from '../../services/gameSocket';
import {CONNECTION_STATE_EVENT} from '../../services/connectionState';
import type {ConnectionState} from '../../services/connectionState';

/**
 * The socket's connection state from its change events. It starts as "online": the badge appears only after a real
 * loss, never as a flash while the page connects for the first time.
 */
export function useConnectionState(): ConnectionState {
    const [state, setState] = useState<ConnectionState>('online');
    useEffect(() => {
        const onChange = (data: { state: ConnectionState }) => setState(data.state);
        gameSocket.on(CONNECTION_STATE_EVENT, onChange);
        return () => gameSocket.off(CONNECTION_STATE_EVENT, onChange);
    }, []);
    return state;
}

/** The badge; nothing while the connection is fine or no game is on the board. */
export function ConnectionBadge({active}: { active: boolean }) {
    const {t} = useI18n();
    const state = useConnectionState();
    const shown = active && state !== 'online';
    return (
        <div role="status" aria-live="polite" data-testid="connection-badge"
             className="absolute top-2 left-1/2 -translate-x-1/2 z-40 pointer-events-none">
            {shown && (
                <span className="inline-flex items-center gap-2 rounded-full bg-black/85 border border-amber-500/70 px-3 py-1.5 text-sm font-semibold text-amber-200 shadow-heavy"
                      data-state={state}>
                    <WifiOff size={16} aria-hidden className={state === 'reconnecting' ? 'motion-safe:animate-pulse' : ''}/>
                    {t(`board.connection.${state}`)}
                </span>
            )}
        </div>
    );
}
