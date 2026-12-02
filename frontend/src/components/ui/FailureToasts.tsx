// --- FILE: frontend/src/components/ui/FailureToasts.tsx ---
// The notices of failed requests (task 36.8): services/failures.ts collects them (showFailure), this component shows
// them at the bottom of the screen above the safe area, each with a close button; they leave by themselves after
// FAILURE_SHOW_MS. A polite live region, so a screen reader hears them without losing its place. Mounted once in App.tsx.

import {useSyncExternalStore} from 'react';
import {AlertTriangle, X} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import {dismissFailure, getFailures, subscribeFailures} from '../../services/failures';

export function FailureToasts() {
    const {t} = useI18n();
    const notices = useSyncExternalStore(subscribeFailures, getFailures, getFailures);
    return (
        <div role="status" aria-live="polite" data-testid="failure-toasts"
             className="fixed inset-x-0 bottom-0 z-[60] flex flex-col items-center gap-2 px-4 pointer-events-none"
             style={{paddingBottom: 'max(1rem, env(safe-area-inset-bottom))'}}>
            {notices.map((notice) => (
                <div key={notice.id} data-testid="failure-toast"
                     className="pointer-events-auto flex items-center gap-2 max-w-md w-full rounded-lg border border-rose-700/70 bg-black/90 pl-3 text-sm text-rose-100 shadow-heavy">
                    <AlertTriangle size={16} aria-hidden className="shrink-0 text-rose-300"/>
                    <span className="flex-1 py-2">{renderUiMessage(notice.message, t)}</span>
                    <button type="button" onClick={() => dismissFailure(notice.id)} aria-label={t('common.close')}
                            className="min-h-11 min-w-11 flex items-center justify-center text-rose-200 hover:text-white">
                        <X size={16} aria-hidden/>
                    </button>
                </div>
            ))}
        </div>
    );
}
