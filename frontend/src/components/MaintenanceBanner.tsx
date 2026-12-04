// --- FILE: frontend/src/components/MaintenanceBanner.tsx ---
// The announced-maintenance notice on every page (task 41.10): the owner announces a moment with
// scripts/site_switches.py, the server sends only the time (services/siteStatus.ts), and this banner says it in the
// player's language and local time. It is read on load and every POLL_MS, and goes away once the moment has passed.
// Like the drain notice it floats over the page (nothing moves), as a polite live region.

import {useEffect, useState} from 'react';
import {Wrench} from 'lucide-react';
import {useI18n} from '../i18n';
import {siteStatusApi} from '../services/siteStatus';
import {quietFailure} from '../services/failures';

/** How often the page asks whether maintenance is announced, ms. */
export const POLL_MS = 5 * 60_000;

export function MaintenanceBanner() {
    const {t, language} = useI18n();
    const [at, setAt] = useState<Date | null>(null);

    useEffect(() => {
        let alive = true;
        const load = () => siteStatusApi.get()
            .then((data) => {
                if (alive) setAt(data.maintenance_at ? new Date(data.maintenance_at) : null);
            })
            .catch(quietFailure('site status'));
        load();
        const timer = window.setInterval(load, POLL_MS);
        return () => {
            alive = false;
            window.clearInterval(timer);
        };
    }, []);

    // The moment passing removes the banner without waiting for the next poll.
    useEffect(() => {
        if (!at) return;
        const timer = window.setTimeout(() => setAt(null), Math.max(0, at.getTime() - Date.now()));
        return () => window.clearTimeout(timer);
    }, [at]);

    if (!at) return null;
    const time = new Intl.DateTimeFormat(language, {weekday: 'short', hour: '2-digit', minute: '2-digit'}).format(at);
    return (
        <div role="status" aria-live="polite" data-testid="maintenance-banner"
             className="fixed top-16 left-1/2 -translate-x-1/2 z-50 pointer-events-none max-w-[calc(100vw-2rem)]">
            <span className="inline-flex items-center gap-2 rounded-full bg-black/85 border border-amber-500/70 px-3 py-1.5 text-sm font-semibold text-amber-200 shadow-heavy">
                <Wrench size={16} aria-hidden/>
                {t('board.connection.maintenance', {time})}
            </span>
        </div>
    );
}
