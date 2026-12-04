// --- FILE: frontend/src/components/auth/TurnstileWidget.tsx ---
// The Cloudflare Turnstile check of the sign-up form (task 41.2, server side - src/services/turnstile.py): shown only
// when the server sends a site key (GET /beta/config). Cloudflare's script is loaded once, on first use (it is allowed
// by the CSP in frontend/security_headers.inc); the widget hands its token to onToken, and an expired or failed check
// clears it, so the form sends a fresh one. Turnstile itself picks the visitor's language.

import {useEffect, useRef} from 'react';

export const TURNSTILE_SCRIPT = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';

interface TurnstileApi {
    render: (element: HTMLElement, options: Record<string, unknown>) => string;
    remove: (widgetId: string) => void;
}

declare global {
    interface Window {
        turnstile?: TurnstileApi;
    }
}

let loading: Promise<TurnstileApi> | null = null;

/** Cloudflare's script, added to the page once; resolves when window.turnstile is there. */
function loadTurnstile(): Promise<TurnstileApi> {
    if (window.turnstile) return Promise.resolve(window.turnstile);
    loading ??= new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = TURNSTILE_SCRIPT;
        script.async = true;
        script.onload = () => (window.turnstile ? resolve(window.turnstile) : reject(new Error('turnstile missing')));
        script.onerror = () => {
            loading = null;
            reject(new Error('turnstile did not load'));
        };
        document.head.appendChild(script);
    });
    return loading;
}

export function TurnstileWidget({siteKey, onToken}: { siteKey: string; onToken: (token: string | null) => void }) {
    const box = useRef<HTMLDivElement>(null);
    useEffect(() => {
        let widgetId: string | null = null;
        let alive = true;
        loadTurnstile().then((api) => {
            if (!alive || !box.current) return;
            widgetId = api.render(box.current, {
                sitekey: siteKey,
                callback: (token: string) => onToken(token),
                'expired-callback': () => onToken(null),
                'error-callback': () => onToken(null),
            });
        }).catch(() => onToken(null));
        return () => {
            alive = false;
            if (widgetId && window.turnstile) window.turnstile.remove(widgetId);
        };
    }, [siteKey, onToken]);
    return <div ref={box} data-testid="turnstile-widget" className="min-h-[65px]"/>;
}
