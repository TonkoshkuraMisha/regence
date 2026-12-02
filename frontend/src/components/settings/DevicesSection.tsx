// --- FILE: frontend/src/components/settings/DevicesSection.tsx ---
// Settings -> "Signed-in devices" (task 36.12): where the account is signed in - the browser and the system (the server
// keeps only their codes, src/services/auth_sessions.py), when it signed in and was last used - with "this device"
// marked and a button to sign any other device out. A copied sign-in cookie is also closed by the server itself (token
// rotation). Data: services/account.ts (GET/DELETE /auth/sessions). Shown to a signed-in player.

import {useCallback, useEffect, useState} from 'react';
import {MonitorSmartphone} from 'lucide-react';
import {format} from 'date-fns';
import {getDateLocale, renderUiMessage, useI18n} from '../../i18n';
import type {MessageKey, UiMessage} from '../../i18n';
import {accountApi} from '../../services/account';
import type {SignedInDevice} from '../../services/account';
import {errorMessage} from '../../services/apiErrors';
import {showFailure} from '../../services/failures';

/** Unix seconds -> a short local date and time. */
const when = (seconds: number) => format(new Date(seconds * 1000), 'd MMM yyyy, HH:mm', {locale: getDateLocale()});

export function DevicesSection({sectionClass, headingClass}: { sectionClass: string; headingClass: string }) {
    const {t} = useI18n();
    const [devices, setDevices] = useState<SignedInDevice[] | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);

    const load = useCallback(() => {
        accountApi.devices().then((r) => setDevices(r.sessions), (err) => setError(errorMessage(err, 'common.networkError')));
    }, []);
    useEffect(load, [load]);

    const signOut = (id: string) => {
        accountApi.signOutDevice(id).then(load).catch(showFailure());
    };

    const name = (device: SignedInDevice) => t('settings.devices.name', {
        browser: t(`settings.devices.browsers.${device.browser}` as MessageKey),
        system: t(`settings.devices.systems.${device.system}` as MessageKey),
    });

    return (
        <section className={sectionClass} data-testid="devices-section">
            <h2 className={headingClass}><MonitorSmartphone size={18} className="text-amber-400" aria-hidden/> {t('settings.devices.title')}</h2>
            <p className="text-sm text-boxwood/80">{t('settings.devices.intro')}</p>
            {error && <p role="alert" className="text-rose-300 text-sm">{renderUiMessage(error, t)}</p>}
            <ul className="flex flex-col gap-2 mt-2">
                {(devices ?? []).map((device) => (
                    <li key={device.id} data-testid="device-row"
                        className="flex flex-wrap items-center justify-between gap-2 rounded border border-amber-900/50 bg-black/30 px-3 py-2">
                        <div className="flex flex-col">
                            <span className="font-bold text-amber-100">
                                {name(device)}{device.current && <span className="ml-2 text-emerald-300 text-sm">{t('settings.devices.thisDevice')}</span>}
                            </span>
                            <span className="text-xs text-boxwood/75">
                                {t('settings.devices.dates', {signedIn: when(device.signed_in_at), lastUsed: when(device.last_used_at)})}
                            </span>
                        </div>
                        {!device.current && (
                            <button type="button" onClick={() => signOut(device.id)} data-testid={`device-sign-out-${device.id}`}
                                    className="min-h-11 px-3 rounded border border-rose-700/60 text-sm text-rose-200 hover:bg-rose-950/50">
                                {t('settings.devices.signOut')}
                            </button>
                        )}
                    </li>
                ))}
            </ul>
        </section>
    );
}
