// --- FILE: frontend/src/components/clubs/coachName.ts ---
// The coach's name on a club card (task 39.162): the server sends a child coach this viewer may not see without a name
// and with coach_hidden (src/services/clubs.py, _card) - "Hidden player", as a hidden child in the club's student list;
// a card without a name otherwise shows "?".

import type {I18n} from '../../i18n';
import type {ClubCard} from '../../services/clubs';

/** The coach's name for a club card's line. */
export function coachName(club: Pick<ClubCard, 'coach' | 'coach_hidden'>, t: I18n['t']): string {
    return club.coach ?? (club.coach_hidden ? t('common.hiddenPlayer') : '?');
}
