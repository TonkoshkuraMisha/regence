// --- FILE: frontend/src/components/chessboard/GuestNotice.tsx ---
// A note for a guest in the game hall (task 23.7, owner decision 28.11.2026: guests play without an account). It says
// what a guest misses (saved games, rating, games against people) and offers sign-in: the button asks App.tsx to
// open the sign-in window (services/signInRequest.ts). The text is a catalog key chosen by the place: the hall banner or
// the "with a human" step of the new-game window.

import {LogIn} from 'lucide-react';
import {useI18n} from '../../i18n';
import type {MessageKey} from '../../i18n';
import {requestSignIn} from '../../services/signInRequest';
import {Button} from '../ui';

interface Props {
    /** What the guest misses here. */
    text: MessageKey;
}

/** A guest's note with a sign-in button. */
export function GuestNotice({text}: Props) {
    const {t} = useI18n();
    return (
        <div data-testid="guest-notice"
             className="flex flex-col gap-2 rounded-md bg-black/35 border border-amber-700/40 px-3 py-2 text-sm text-boxwood-light shrink-0">
            <p className="leading-snug">{t(text)}</p>
            <Button size="sm" icon={<LogIn size={15}/>} onClick={requestSignIn} className="self-start">
                {t('nav.login')}
            </Button>
        </div>
    );
}
