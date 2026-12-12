// --- FILE: frontend/src/components/ui/LoadFailed.tsx ---
// "Could not load" in place of a list (task 48.12): a failed request used to leave an empty list, which reads as
// "there is nothing" - no games, no posts, no openings - when the truth is "no connection". This shows the error text
// (the server's code text, or common.noConnection) and a "Try again" button that asks again. useRetry gives the
// counter an effect depends on, so "Try again" re-runs it; loadFailure turns a caught error into the text.

import {useCallback, useState} from 'react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';

/** The text of a failed load: the server's error code if it sent one, otherwise "no connection". */
export function loadFailure(err: unknown): UiMessage {
    return errorMessage(err, 'common.noConnection');
}

/** [attempt, retry]: put attempt into the loading effect's dependencies; retry() runs it again. */
export function useRetry(): [number, () => void] {
    const [attempt, setAttempt] = useState(0);
    const retry = useCallback(() => setAttempt((n) => n + 1), []);
    return [attempt, retry];
}

export function LoadFailed({error, onRetry, testId = 'load-failed'}: {
    error: UiMessage;
    onRetry: () => void;
    testId?: string;
}) {
    const {t} = useI18n();
    return (
        <div role="alert" data-testid={testId}
             className="flex flex-wrap items-center gap-2 rounded border border-rose-900/50 bg-black/30 px-3 py-2 text-sm text-rose-200">
            <span>{renderUiMessage(error, t)}</span>
            <button type="button" onClick={onRetry} data-testid={`${testId}-retry`}
                    className="rounded border border-amber-800/70 px-2 py-0.5 text-amber-200 hover:bg-black/30 cursor-pointer">
                {t('common.retry')}
            </button>
        </div>
    );
}
