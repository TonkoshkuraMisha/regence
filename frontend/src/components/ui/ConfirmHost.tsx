// --- FILE: frontend/src/components/ui/ConfirmHost.tsx ---
// The confirmation window of the whole client (task 48.9): answers services/confirm.ts. Built on the shared Modal, so it
// has the site's look, closes on Esc and keeps the keyboard inside (task 48.8); Esc, the cross and the backdrop answer
// "no". Questions asked while one is open wait their turn. Mounted once, by App.tsx. Texts: the caller's message and the
// common.confirmTitle / confirmAction / cancel keys.

import {useCallback, useEffect, useState} from 'react';
import {useI18n} from '../../i18n';
import {setConfirmAsker} from '../../services/confirm';
import type {ConfirmRequest} from '../../services/confirm';
import {Modal} from './Modal';
import {Button} from './Button';

interface Pending extends ConfirmRequest {
    resolve: (answer: boolean) => void;
}

export function ConfirmHost() {
    const {t} = useI18n();
    const [queue, setQueue] = useState<Pending[]>([]);

    useEffect(() => {
        setConfirmAsker((request) => new Promise<boolean>((resolve) => {
            setQueue((current) => [...current, {...request, resolve}]);
        }));
        return () => setConfirmAsker(null);
    }, []);

    const current = queue[0];
    const answer = useCallback((value: boolean) => {
        setQueue(([first, ...rest]) => {
            first?.resolve(value);
            return rest;
        });
    }, []);
    const cancel = useCallback(() => answer(false), [answer]);

    return (
        <Modal open={current !== undefined} onClose={cancel} title={t('common.confirmTitle')} testId="confirm-dialog">
            <p className="text-sm text-boxwood-light whitespace-pre-line" data-testid="confirm-message">{current?.message}</p>
            <div className="flex justify-end gap-2 pt-1">
                <Button variant="secondary" onClick={cancel} data-testid="confirm-cancel">{t('common.cancel')}</Button>
                {/* Every question here is about an irreversible action (task 46.4): the one "danger" colour of the site. */}
                <Button variant="danger" onClick={() => answer(true)} data-testid="confirm-ok">
                    {current?.confirmLabel ?? t('common.confirmAction')}
                </Button>
            </div>
        </Modal>
    );
}
