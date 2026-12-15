// --- FILE: frontend/src/config/players.ts ---
// Player names sent by the server - in the player's language. For bots the server stores neutral names
// (src/api/bots.py): a historical bot - its id ("morphy"), the shared workshop opponent - "workshop_opponent",
// an archetype in the game archive - "archetype:<id>". A deleted account keeps the name "deleted_<id>" in its opponents'
// games (src/services/account.anonymise): it is shown as "Deleted player" (task 46.9). Ordinary player names are shown
// as is.

import {hasMessage, t as translateNow, uiMessage} from '../i18n';
import type {I18n, MessageParam} from '../i18n';
import {ARCHETYPE_PREFIX} from './archetypes';
import {HISTORICAL_BOTS} from './champions';
import type {HistoricalBotId} from './champions';

export const WORKSHOP_OPPONENT_USERNAME = 'workshop_opponent';
/**
 * The name of an anonymised (deleted) account is this prefix and its id - the server's
 * username_policy.ANONYMISED_NAME_PREFIX, which no one may register (tests/test_deleted_player_name.py keeps them equal).
 */
export const ANONYMISED_NAME_PREFIX = 'deleted_';
const ANONYMISED_NAME = new RegExp(`^${ANONYMISED_NAME_PREFIX}\\d+$`);

/** Whether the name is a deleted account's: it has no profile, and it is shown as "Deleted player". */
export function isDeletedPlayer(username: string | null | undefined): boolean {
    return Boolean(username && ANONYMISED_NAME.test(username));
}

function historicalBotId(username: string): HistoricalBotId | null {
    const id = username.toLowerCase().replace(/_bot$/, '');
    return id in HISTORICAL_BOTS ? (id as HistoricalBotId) : null;
}

/** Player name as a message: a bot or archetype label from the catalog, otherwise the name as is. */
export function playerNameMessage(username: string | null | undefined): MessageParam {
    if (!username) return '';
    if (isDeletedPlayer(username)) return uiMessage('common.deletedPlayer');
    const botId = historicalBotId(username);
    if (botId) return uiMessage(`bots.profiles.${botId}.playerLabel`);
    if (username === WORKSHOP_OPPONENT_USERNAME) return uiMessage('bots.workshopTitle');
    if (username.startsWith(ARCHETYPE_PREFIX)) {
        const key = `archetypes.${username.slice(ARCHETYPE_PREFIX.length)}.name`;
        if (hasMessage(key)) return uiMessage(key);
    }
    return username;
}

/** Player name for display in the current language of the component (t from useI18n) or of the application. */
export function displayPlayerName(username: string | null | undefined, t: I18n['t'] = translateNow): string {
    const message = playerNameMessage(username);
    if (typeof message !== 'object') return String(message);
    return 'text' in message ? message.text : t(message.key);
}

/** Ladder step opponent: a historical bot - by id, an archetype - by archetype id. */
export function ladderOpponentName(kind: 'historical' | 'archetype', id: string, t: I18n['t'] = translateNow): string {
    if (kind === 'historical') {
        const key = `bots.profiles.${id}.shortName`;
        return hasMessage(key) ? t(key) : id;
    }
    const key = `archetypes.${id}.name`;
    return hasMessage(key) ? t(key) : id;
}
