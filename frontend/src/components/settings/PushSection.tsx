// Settings -> "Notifications on this device" (task 24.2): a switch for system notifications about a correspondence move,
// a challenge, a club's homework and the other kinds of services/pushTexts.ts. Shown only where it can work: in the
// build with a service worker, on a site with a push key; a blocked permission gets a hint instead of the switch. While
// push is on, the templates are stored again in the current language, so a language change reaches the notifications.
// Network and browser calls: services/push.ts.

import {useEffect, useState} from 'react';
import {Bell} from 'lucide-react';
import {useI18n} from '../../i18n';
import {currentSubscription, disablePush, enablePush, pushState, storeTemplates} from '../../services/push';
import type {PushState} from '../../services/push';

export function PushSection({sectionClass, headingClass}: { sectionClass: string; headingClass: string }) {
    const {t} = useI18n();
    const [state, setState] = useState<PushState | null>(null);
    const [enabled, setEnabled] = useState(false);
    const [busy, setBusy] = useState(false);

    useEffect(() => {
        let alive = true;
        pushState().then(async (next) => {
            if (!alive) return;
            setState(next);
            if (next === 'ready' && await currentSubscription()) {
                setEnabled(true);
                await storeTemplates(t);
            }
        }).catch(() => setState('unsupported'));
        return () => {
            alive = false;
        };
    }, [t]);

    if (state === null || state === 'unsupported' || state === 'off') return null;

    const toggle = async () => {
        setBusy(true);
        try {
            if (enabled) {
                await disablePush();
                setEnabled(false);
            } else {
                const on = await enablePush(t);
                setEnabled(on);
                if (!on) setState(await pushState());
            }
        } finally {
            setBusy(false);
        }
    };

    return (
        <section className={sectionClass} data-testid="settings-push">
            <h2 className={headingClass}><Bell size={18} className="text-amber-400"/> {t('settings.push.title')}</h2>
            <p className="text-sm mb-3">{t('settings.push.intro')}</p>
            {state === 'denied' ? (
                <p className="text-sm text-boxwood/85" data-testid="settings-push-denied">{t('settings.push.denied')}</p>
            ) : (
                <label className="flex items-center gap-2 text-sm cursor-pointer">
                    <input type="checkbox" checked={enabled} disabled={busy} onChange={() => void toggle()}
                           data-testid="settings-push-toggle"/>
                    {t('settings.push.toggle')}
                </label>
            )}
        </section>
    );
}
