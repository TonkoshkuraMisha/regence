// --- FILE: frontend/src/components/GuestNotice.tsx ---
// A note for a guest (task 23.7, owner decision 28.11.2026: guests play bots and solve puzzles without an account). It
// says what a guest misses (saved games, rating, games against people) and offers sign-in: the button asks App.tsx to
// open the sign-in window (services/signInRequest.ts). The text is a catalog key chosen by the place: the hall banner,
// the "with a human" step of the new-game window, the result of a guest's puzzle. The compact form is one quiet line with a
// sign-in link (the game hall, 29.11: a four-line box there pushed the lobby down, and the header has its own sign-in).

import {LogIn} from 'lucide-react';
import {useI18n} from '../i18n';
import type {MessageKey} from '../i18n';
import {requestSignIn} from '../services/signInRequest';
import {Button} from './ui';

interface Props {
    /** What the guest misses here. */
    text: MessageKey;
    /** One line with a sign-in link instead of a box with a button. */
    compact?: boolean;
    /** The test hook of the place (default guest-notice). */
    testId?: string;
}

/** A guest's note with a sign-in button. */
export function GuestNotice({text, compact = false, testId = 'guest-notice'}: Props) {
    const {t} = useI18n();
    if (compact) {
        return (
            <p data-testid={testId} className="text-xs text-boxwood/75 leading-snug shrink-0 px-1">
                {t(text)}{' '}
                <button type="button" onClick={requestSignIn}
                        className="text-amber-300 hover:text-amber-200 underline underline-offset-2 cursor-pointer">
                    {t('nav.login')}
                </button>
            </p>
        );
    }
    return (
        <div data-testid={testId}
             className="flex flex-col gap-2 rounded-md bg-black/35 border border-amber-700/40 px-3 py-2 text-sm text-boxwood-light shrink-0">
            <p className="leading-snug">{t(text)}</p>
            <Button size="sm" icon={<LogIn size={15}/>} onClick={requestSignIn} className="self-start">
                {t('nav.login')}
            </Button>
        </div>
    );
}
