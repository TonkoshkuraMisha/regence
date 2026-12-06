// --- FILE: frontend/src/components/PlayerMarks.tsx ---
// The marks after a player's name (owner request 01.12.2026): a robot first for a bot (task 41.36), then the best
// tournament place of the day (PodiumCup -
// the highest achievement goes right after the name), then the patron's wreath of a sponsor (SponsorBadge). One row with a
// fixed gap and room for two or three marks: it never shrinks, so a long name is the one that gets cut, not a mark. The
// data are the server's (sponsor and podium fields of a player card, src/services/player_marks.py). Used next to names
// in the profile, the leaderboard, the player search, messages, the feed and the player bars of a game.

import {useI18n} from '../i18n';
import {PodiumCup} from './PodiumCup';
import {SponsorBadge} from './SponsorBadge';

/** The robot mark of a bot (an emoji - nothing to draw; named for screen readers). */
export function BotMark({size = 18, label}: { size?: number; label: string }) {
    return (
        <span role="img" aria-label={label} title={label} data-testid="bot-mark"
              className="leading-none" style={{fontSize: Math.round(size * 0.85)}}>🤖</span>
    );
}

interface Props {
    sponsor?: boolean;
    /** The player is a bot (house bots in arenas, task 41.36): a robot mark, so a bot is never taken for a person. */
    bot?: boolean;
    podium?: number | null;
    /** Mark size in px (18 next to a name in a list, larger in the profile heading). */
    size?: number;
    /** false inside another link (a search result, a conversation): the sponsor badge is then not a link itself. */
    link?: boolean;
}

/** The row of marks; nothing when the player has none. */
export function PlayerMarks({sponsor, podium, bot, size = 18, link = true}: Props) {
    const {t} = useI18n();
    if (!sponsor && !podium && !bot) return null;
    return (
        <span className="inline-flex items-center gap-1 shrink-0 align-middle" data-testid="player-marks">
            {bot && <BotMark size={size} label={t('common.botMark')}/>}
            <PodiumCup place={podium} size={size}/>
            <SponsorBadge sponsor={sponsor} size={size} link={link}/>
        </span>
    );
}
