// --- FILE: frontend/src/components/ServerDrainBanner.tsx ---
// The "server is restarting" notice (task 35.10). While the server drains - for the few seconds an update stops its old
// API (scripts/deploy/update.sh), or before a planned stop of the whole site - running games go on, new ones are refused
// (server_draining), and every connected player gets the server_draining event, also on connecting during the drain;
// server_drain_ended (or the drain deadline passing) removes the notice. Server side - src/services/drain.py. It floats at the bottom of the window, so nothing on the page - the board least of all -
// moves when it appears; a polite live region, so a screen reader hears it too.

import {useEffect, useState} from 'react';
import {RefreshCw} from 'lucide-react';
import {useI18n} from '../i18n';
import {gameSocket} from '../services/gameSocket';

/** The drain deadline (ms) while the server drains, otherwise null. */
export function useServerDrain(): number | null {
    const [deadlineMs, setDeadlineMs] = useState<number | null>(null);
    useEffect(() => {
        const onDraining = (data: { deadline_ms?: number }) => setDeadlineMs(Number(data.deadline_ms) || null);
        const onEnded = () => setDeadlineMs(null);
        gameSocket.on('server_draining', onDraining);
        gameSocket.on('server_drain_ended', onEnded);
        return () => {
            gameSocket.off('server_draining', onDraining);
            gameSocket.off('server_drain_ended', onEnded);
        };
    }, []);
    // A drain nobody stopped ends by itself on the server: the notice goes away at the same time.
    useEffect(() => {
        if (deadlineMs === null) return;
        const timer = setTimeout(() => setDeadlineMs(null), Math.max(0, deadlineMs - Date.now()));
        return () => clearTimeout(timer);
    }, [deadlineMs]);
    return deadlineMs;
}

export function ServerDrainBanner() {
    const {t} = useI18n();
    const deadlineMs = useServerDrain();
    return (
        <div role="status" aria-live="polite" data-testid="server-drain-banner"
             className="fixed bottom-3 left-1/2 -translate-x-1/2 z-50 pointer-events-none max-w-[calc(100vw-2rem)]">
            {deadlineMs !== null && (
                <span className="inline-flex items-center gap-2 rounded-full bg-black/85 border border-amber-500/70 px-3 py-1.5 text-sm font-semibold text-amber-200 shadow-heavy">
                    <RefreshCw size={16} aria-hidden/>
                    {t('board.connection.draining')}
                </span>
            )}
        </div>
    );
}
