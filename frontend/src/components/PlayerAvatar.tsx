// --- FILE: frontend/src/components/PlayerAvatar.tsx ---
// Player avatar (task 18.4; task 48.30): a picture of a set bundled with the site on a coloured background - a piece of
// one of the site's free piece sets or an illustrated portrait (the registry and the code format: config/avatars.ts). The
// player chooses an avatar in the settings; until chosen, the avatar is a Lewis piece computed from the name. No outside
// avatar service: the player's name does not go to a foreign server. The code is stored in the profile on the server
// (the avatar field, saved via services/profileSettings.ts), which accepts only registered codes (src/services/avatars.py).
// Used in the header, leaderboard, profile and the settings' picker (components/AvatarPicker.tsx, a module of its own so
// that the picker rides in the lazy settings chunk, not in every first load). With `presence` the player's status dot
// (task 44.1, components/PresenceDot.tsx) sits on its corner.

import {AVATAR_BACKGROUNDS, AVATAR_PIECES, parseAvatar} from '../config/avatars';
import {PresenceDot} from './PresenceDot';

/** FNV-1a over the name characters: a stable number from which the default piece and background are chosen. */
function hash(text: string): number {
    let h = 2166136261;
    for (const ch of text) h = Math.imul(h ^ ch.codePointAt(0)!, 16777619);
    return h >>> 0;
}

/** Avatar code: the chosen one if it is valid, otherwise a Lewis piece by the player's name. */
export function avatarCode(username: string, chosen?: string | null): string {
    if (chosen && parseAvatar(chosen)) return chosen;
    const h = hash(username.toLowerCase());
    return `${AVATAR_PIECES[h % AVATAR_PIECES.length]}-${(h >>> 8) % AVATAR_BACKGROUNDS.length}`;
}

/** Player avatar: the chosen one or computed from the name; alt is empty if a name is already next to it. */
export function PlayerAvatar({username, avatar, className = 'w-8 h-8', alt = '', sponsor = false, presence = false}: {
    username: string; avatar?: string | null; className?: string; alt?: string;
    /** A sponsor (task 25.4) gets a gold ring around the photo, matching the patron's gold wreath next to the name. */
    sponsor?: boolean;
    /**
     * Show the player's status dot on the corner (task 44.1); off for one's own header avatar and the picker. "large" - the
     * big dot of the big avatar on the profile's new header (task 44.2).
     */
    presence?: boolean | 'large';
}) {
    const code = avatarCode(username, avatar);
    const picture = parseAvatar(code)!;
    // A portrait fills its square (the figure reaches the bottom edge); a piece stands inside it with a margin.
    const size = picture.kind === 'people' ? 'w-full h-full' : 'w-[86%] h-[86%]';
    const image = (
        <span className={`inline-flex items-center justify-center overflow-hidden shrink-0 ${className}${sponsor ? ' ring-2 ring-amber-400' : ''}`}
              style={{backgroundColor: AVATAR_BACKGROUNDS[picture.background]}} data-testid="player-avatar" data-avatar={code}>
            <img loading="eager" src={picture.src} alt={alt} className={`${size} object-contain`} draggable={false}/>
        </span>
    );
    if (!presence) return image;
    return (
        <span className="relative inline-flex shrink-0">
            {image}
            <PresenceDot username={username} shape="badge" large={presence === 'large'}/>
        </span>
    );
}
