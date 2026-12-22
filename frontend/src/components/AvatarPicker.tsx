// --- FILE: frontend/src/components/AvatarPicker.tsx ---
// The avatar choice of the settings (task 18.4; task 48.30): a kind (pieces or people), a set of that kind, a picture
// of the set and a background colour, from the registry of config/avatars.ts walked by config/avatarChoice.ts; every
// picture is drawn by PlayerAvatar. Only the settings page uses it, so it is a module of its own and rides in that
// page's lazy chunk - the first load of every page carries just PlayerAvatar (the budget of
// scripts/check-bundle-size.mjs). The chosen code is saved by the settings (services/profileSettings.ts); the server
// accepts only registered codes (src/services/avatars.py).

import {useState} from 'react';
import {
    AVATAR_BACKGROUNDS, AVATAR_KINDS, type AvatarKind, type AvatarSet, isPieceSet, parseAvatar,
} from '../config/avatars';
import {avatarCodeOf, setItems, setKind, setsOfKind} from '../config/avatarChoice';
import {useI18n} from '../i18n';
import {PlayerAvatar, avatarCode} from './PlayerAvatar';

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
