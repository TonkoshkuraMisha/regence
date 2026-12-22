// --- FILE: frontend/src/components/PlayerAvatar.tsx ---
// Player avatar (task 18.4; task 48.30): a picture of a set bundled with the site on a coloured background - a piece of
// one of the site's free piece sets or an illustrated portrait (the registry and the code format: config/avatars.ts). The
// player chooses an avatar in the settings; until chosen, the avatar is a Lewis piece computed from the name. No outside
// avatar service: the player's name does not go to a foreign server. The code is stored in the profile on the server
// (the avatar field, saved via services/profileSettings.ts), which accepts only registered codes (src/services/avatars.py).
// Used in the leaderboard, profile, settings (AvatarPicker) and the header. With `presence` the player's status dot
// (task 44.1, components/PresenceDot.tsx) sits on its corner.

import {useState} from 'react';
import {
    AVATAR_BACKGROUNDS, AVATAR_KINDS, AVATAR_PIECES, type AvatarKind, type AvatarSet, avatarCodeOf, isPieceSet, parseAvatar,
    setItems, setKind, setsOfKind,
} from '../config/avatars';
import {useI18n} from '../i18n';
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
    /** Show the player's status dot on the corner (task 44.1); off for one's own header avatar and the picker. */
    presence?: boolean;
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
            <PresenceDot username={username} shape="badge"/>
        </span>
    );
}

/**
 * Avatar choice in the settings: a kind (pieces or people), a set of that kind, a picture of the set and a background
 * colour. A click on a picture or a colour changes the avatar at once; a click on a kind or a set only shows its pictures.
 */
export function AvatarPicker({username, value, onChange}: { username: string; value: string | null; onChange: (code: string) => void }) {
    const {t} = useI18n();
    const current = parseAvatar(avatarCode(username, value))!;
    const [shownSet, setShownSet] = useState<AvatarSet>(current.set);
    const shownKind = setKind(shownSet);
    const setName = (set: AvatarSet) => isPieceSet(set)
        ? t(`appearance.pieceSets.${set}.shortName`) : t(`settings.avatarSets.${set}`);
    const chip = (selected: boolean) =>
        `px-2.5 py-1 rounded-md border cursor-pointer ${selected ? 'border-amber-400 bg-amber-900/40 text-amber-200' : 'border-acacia-light/40 text-boxwood hover:border-amber-400/60'}`;
    return (
        <div className="flex flex-col gap-2" data-testid="avatar-picker">
            {/* Toggle buttons rather than tabs: a kind only filters the set row below, it opens no panel of its own. */}
            <div className="flex flex-wrap gap-1.5">
                {AVATAR_KINDS.map((kind: AvatarKind) => (
                    <button key={kind} type="button" aria-pressed={kind === shownKind} data-testid={`avatar-kind-${kind}`}
                            onClick={() => setShownSet(kind === current.kind ? current.set : setsOfKind(kind)[0])}
                            className={`${chip(kind === shownKind)} text-sm`}>
                        {t(`settings.avatarKinds.${kind}`)}
                    </button>
                ))}
            </div>
            <div className="flex flex-wrap gap-1.5">
                {setsOfKind(shownKind).map((set) => (
                    <button key={set} type="button" aria-pressed={set === shownSet} data-testid={`avatar-set-${set}`}
                            onClick={() => setShownSet(set)} className={`${chip(set === shownSet)} text-xs`}>
                        {setName(set)}
                    </button>
                ))}
            </div>
            <div className="grid grid-cols-5 sm:grid-cols-8 gap-1.5 max-w-xl">
                {setItems(shownSet).map((item) => {
                    const selected = shownSet === current.set && item === current.item;
                    const code = avatarCodeOf(shownSet, item, current.background);
                    return (
                        <button key={item} type="button" aria-pressed={selected}
                                data-testid={shownKind === 'pieces' ? `avatar-piece-${item}` : `avatar-portrait-${item}`}
                                onClick={() => onChange(code)}
                                className={`rounded-md p-0.5 border-2 cursor-pointer ${selected ? 'border-amber-400' : 'border-transparent'}`}>
                            <PlayerAvatar username={username} avatar={code} className="w-14 h-14 rounded-md"/>
                        </button>
                    );
                })}
            </div>
            <div className="flex flex-wrap gap-1.5">
                {AVATAR_BACKGROUNDS.map((color, index) => (
                    <button key={color} type="button" aria-pressed={index === current.background} data-testid={`avatar-bg-${index}`}
                            aria-label={color} onClick={() => onChange(avatarCodeOf(current.set, current.item, index))}
                            className={`w-7 h-7 rounded-full border-2 cursor-pointer ${index === current.background ? 'border-amber-300' : 'border-black/40'}`}
                            style={{backgroundColor: color}}/>
                ))}
            </div>
        </div>
    );
}
