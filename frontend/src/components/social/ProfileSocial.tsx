// --- FILE: frontend/src/components/social/ProfileSocial.tsx ---
// Another player's profile (task 17.1): whether they are online (the status dot, PresenceDot.tsx, task 44.1), follow (mutual - "friends"), direct challenge and direct message (30.1).
// The challenge is created on the main board (the socket is open there and the time control is chosen): the page passes the name via
// location.state.challenge. Data: socialApi.relation, follow and unfollow (services/social.ts, /api/v1/social); the block is
// hidden for a guest and on one's own profile. Rendered in Profile.tsx. Any player can be challenged - no strength thresholds.
// "Message" is hidden when either side is in kid mode (task 23.1): the server refuses such messages anyway.
// "Block" / "Unblock" (task 46.8): blocking is reachable from the profile, not only inside a conversation; the state is
// relation.blocked, the action messagesApi.block / unblock (/api/v1/messages/block). Hidden in one's own kid mode: the
// server refuses the messages section to a child (dm_kid_mode) - whether a child may block is the owner's question Q-1.

import {useEffect, useState} from 'react';
import {useNavigate} from 'react-router-dom';
import {Ban, MessageSquare, Swords, UserCheck, UserPlus} from 'lucide-react';
import {useI18n} from '../../i18n';
import {getToken} from '../../services/authToken';
import {socialApi} from '../../services/social';
import {messagesApi} from '../../services/messages';
import {confirmAction} from '../../services/confirm';
import type {Relation} from '../../services/social';
import {ReportButton} from './ModerationPage';
import {PresenceDot} from '../PresenceDot';
import {useKidMode} from '../../services/kidMode';
import {quietFailure, showFailure} from '../../services/failures';
import {buttonClasses} from '../ui/Button';

/** Action panel over another player's profile: "online" status, follow, challenge, message, block and report. */
export function ProfileSocial({username, kidMode: theirKidMode = false}: { username: string; kidMode?: boolean }) {
    const {t} = useI18n();
    const myKidMode = useKidMode();
    const navigate = useNavigate();
    const [relation, setRelation] = useState<Relation | null>(null);

    useEffect(() => {
        if (!getToken()) return;
        socialApi.relation(username).then(setRelation).catch((err) => {
            quietFailure('profile relation')(err);
            setRelation(null);
        });
    }, [username]);

    if (!relation || relation.self) return null;

    const toggle = () => (relation.following ? socialApi.unfollow(username) : socialApi.follow(username))
        .then(setRelation).catch(showFailure());
    const toggleBlock = async () => {
        if (!relation.blocked && !await confirmAction(t('dm.blockConfirm', {name: relation.username}))) return;
        (relation.blocked ? messagesApi.unblock(username) : messagesApi.block(username))
            .then(() => socialApi.relation(username)).then(setRelation).catch(showFailure());
    };

    return (
        <div className="flex flex-wrap items-center justify-center gap-2 mt-3 z-10 text-sm" data-testid="profile-social">
            <PresenceDot username={username}/>
            {relation.friends && <span className="text-emerald-300" data-testid="profile-friends">{t('social.friends')}</span>}
            <button type="button" onClick={() => void toggle()} data-testid="profile-follow"
                    className={buttonClasses('secondary', 'sm')}>
                {relation.following ? <UserCheck size={14}/> : <UserPlus size={14}/>}
                {t(relation.following ? 'social.unfollow' : 'social.follow')}
            </button>
            <button type="button" onClick={() => navigate('/', {state: {challenge: username}})} data-testid="profile-challenge"
                    className={buttonClasses('primary', 'sm', 'flex gap-1')}>
                <Swords size={14}/> {t('social.challenge')}
            </button>
            {!myKidMode && !theirKidMode && (
                <button type="button" onClick={() => navigate(`/messages/${encodeURIComponent(username)}`)} data-testid="profile-message"
                        className={buttonClasses('secondary', 'sm')}>
                    <MessageSquare size={14}/> {t('dm.write')}
                </button>
            )}
            {!myKidMode && (
                <button type="button" onClick={() => void toggleBlock()} data-testid="profile-block"
                        className={buttonClasses('secondary', 'sm')}>
                    <Ban size={14}/> {t(relation.blocked ? 'dm.unblock' : 'dm.block')}
                </button>
            )}
            <ReportButton username={username}/>
        </div>
    );
}
