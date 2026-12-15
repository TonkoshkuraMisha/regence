// --- FILE: frontend/src/components/social/BlockButton.tsx ---
// Blocking from wherever one player meets another (task 46.8, S-3): the profile, the game chat, a post and a comment.
// One rule for all of them: confirmAndBlock asks first (the same question as the messages page, dm.blockConfirm) and
// then blocks through messagesApi.block (/api/v1/messages/block) - the one block list the server checks on every channel
// (contact_rules). A child blocks too (owner decision 15.12.2026, Q-1). BlockButton is the small icon next to someone's
// text, like the report flag; after the block it says "Blocked". Unblocking stays in the profile and on the messages page.

import {useState} from 'react';
import {Ban} from 'lucide-react';
import {useI18n} from '../../i18n';
import type {I18n} from '../../i18n';
import {confirmAction} from '../../services/confirm';
import {messagesApi} from '../../services/messages';
import {showFailure} from '../../services/failures';

/** Ask, then block `username`; true when the block was made, false when the player said no. Throws on a refusal. */
export async function confirmAndBlock(username: string, t: I18n['t']): Promise<boolean> {
    if (!await confirmAction(t('dm.blockConfirm', {name: username}))) return false;
    await messagesApi.block(username);
    return true;
}

/** The block icon next to another player's text; onBlocked lets the surrounding panel react (the game chat closes). */
export function BlockButton({username, size = 12, onBlocked}: { username: string; size?: number; onBlocked?: (username: string) => void }) {
    const {t} = useI18n();
    const [blocked, setBlocked] = useState(false);
    if (blocked) return <span className="text-[12px] text-boxwood/60" data-testid="block-done">{t('dm.blockedDone')}</span>;
    const block = () => confirmAndBlock(username, t).then((made) => {
        if (!made) return;
        setBlocked(true);
        onBlocked?.(username);
    }).catch(showFailure());
    return (
        <button type="button" onClick={() => void block()} aria-label={t('dm.blockName', {name: username})}
                title={t('dm.blockName', {name: username})} data-testid="block-player"
                className="text-boxwood/55 hover:text-rose-300 align-middle">
            <Ban size={size} className="inline"/>
        </button>
    );
}
