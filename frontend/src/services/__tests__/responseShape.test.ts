// --- FILE: frontend/src/services/__tests__/responseShape.test.ts ---
// Shape guards of server answers (services/responseShape.ts, task 48.16) and the check of one's own profile.

import {describe, expect, it} from 'vitest';
import {isOwnAccount} from '../account';
import {isArenaDetail, isArenaList} from '../arenas';
import {isTournament, isTournamentList} from '../tournaments';
import {isLeaderboard, isProfileGamesPage, isRatingHistory, isUserProfile} from '../profile';
import {isSimulList, isSimulView} from '../simuls';
import {isEventCard, isEventList} from '../events';
import {isLeagueTable, isMyTeam} from '../teams';
import {isInbox} from '../social';
import {isBotGameList, isLiveGameList} from '../watch';
import {isQueuePlayerList} from '../lobby';
import {arrayOf, isBoolean, isNumber, isRecord, isString, nullable, recordOf, shape} from '../responseShape';

describe('responseShape', () => {
    it('scalars: a finite number, a string, a boolean', () => {
        expect(isNumber(1.5)).toBe(true);
        expect(isNumber(Number.NaN)).toBe(false);
        expect(isNumber('1')).toBe(false);
        expect(isString('')).toBe(true);
        expect(isBoolean(false)).toBe(true);
        expect(isBoolean(0)).toBe(false);
    });

    it('a record is a plain object, not null or an array', () => {
        expect(isRecord({})).toBe(true);
        expect(isRecord(null)).toBe(false);
        expect(isRecord([])).toBe(false);
    });

    it('nullable and arrayOf', () => {
        expect(nullable(isString)(null)).toBe(true);
        expect(nullable(isString)(undefined)).toBe(false);
        expect(arrayOf(isNumber)([1, 2])).toBe(true);
        expect(arrayOf(isNumber)([1, '2'])).toBe(false);
        expect(arrayOf(isNumber)({length: 0})).toBe(false);
    });

    it('shape: required fields must fit, optional ones may be missing, unnamed ones are not checked', () => {
        const guard = shape<{id: number; name?: string}>({id: isNumber}, {name: isString});
        expect(guard({id: 1})).toBe(true);
        expect(guard({id: 1, name: 'Ann', extra: [1]})).toBe(true);
        expect(guard({id: 1, name: 5})).toBe(false);
        expect(guard({name: 'Ann'})).toBe(false);
        expect(guard('id')).toBe(false);
    });
});

describe('isOwnAccount', () => {
    it("the server's profile fits", () => {
        expect(isOwnAccount({
            id: 7, username: 'Ann', blitz_rating: 1500, bullet_rating: 1400, email: null, avatar: null,
            translation_helper: false, show_presence: true, kid_mode: false, kid_guardian_code: false, provisional: ['bullet'],
        })).toBe(true);
    });

    it('a field of the wrong type does not', () => {
        expect(isOwnAccount({id: '7', username: 'Ann'})).toBe(false);
        expect(isOwnAccount({id: 7, blitz_rating: '1500'})).toBe(false);
        expect(isOwnAccount({id: 7, kid_mode: 'yes'})).toBe(false);
        expect(isOwnAccount(null)).toBe(false);
    });
});

describe('tournament answers', () => {
    const tournament = {
        id: 7, format: 'swiss', size: 4, status: 'active', base_time_ms: 300000, increment_ms: 2000, current_round: 1,
        created_at: '2026-12-14T10:00:00Z', finished_at: null, my_seat: 4, withdrawn: false, event_key: null,
        players: [{seat: 1, kind: 'bot', user_id: null, bot_key: 'morphy', personality_name: null, rating: 2150, place: null,
            eliminated_round: null, config: null}],
        games: [{id: 1, round: 1, board: 1, stage: 'main', white_seat: 1, black_seat: 4, base_time_ms: 300000,
            increment_ms: 2000, result: null, game_id: null}],
        standings: [{seat: 1, points: 0.5, head_to_head: 0, sonneborn_berger: 0, buchholz: 1, place: 1}],
    };

    it("the server's tournament fits, a new word in a status too", () => {
        expect(isTournament(tournament)).toBe(true);
        expect(isTournament({...tournament, status: 'paused'})).toBe(true);
    });

    it('a broken player, game or table row does not', () => {
        expect(isTournament({...tournament, players: [{seat: '1', kind: 'bot', rating: 2150}]})).toBe(false);
        expect(isTournament({...tournament, games: [{id: 1, round: 1, white_seat: 1}]})).toBe(false);
        expect(isTournament({...tournament, standings: null})).toBe(false);
    });

    it('the list: an array of summaries', () => {
        const summary = {id: 7, format: 'swiss', size: 4, status: 'finished', created_at: 'x', my_place: 1, current_round: 3,
            my_game_ready: false};
        expect(isTournamentList([summary])).toBe(true);
        expect(isTournamentList([])).toBe(true);
        expect(isTournamentList({items: [summary]})).toBe(false);
        expect(isTournamentList([{...summary, my_place: 'first'}])).toBe(false);
    });
});

describe('isUserProfile', () => {
    const profile = {
        id: 7, username: 'Alice', avatar: null, sponsor: false, podium: null, kid_mode: false, bullet_rating: 1401,
        blitz_rating: 1502, rapid_rating: 1603, classical_rating: 1704, created_at: '2026-03-15T10:00:00Z',
        ladder: {rating: 1200, games: 0, step: 1, total: 12}, arena_trophies: {gold: 1, silver: 0, bronze: 2},
    };

    it("the server's public profile fits", () => {
        expect(isUserProfile(profile)).toBe(true);
    });

    it('a missing rating, a broken ladder or trophies do not', () => {
        const {rapid_rating: _dropped, ...withoutRapid} = profile;
        expect(isUserProfile(withoutRapid)).toBe(false);
        expect(isUserProfile({...profile, ladder: {rating: '1200'}})).toBe(false);
        expect(isUserProfile({...profile, arena_trophies: null})).toBe(false);
    });
});

describe('profile lists', () => {
    it('a games page: rows with id, status and result, the total when present', () => {
        const row = {game_id: 5, white_username: null, white_rating: null, black_username: 'Bob', black_rating: 1500,
            status: 'checkmate', is_rated: true, result: '1-0', pgn_date: null, site: null, eco: 'C20', finished_at: null};
        expect(isProfileGamesPage({items: [row], total: 1})).toBe(true);
        expect(isProfileGamesPage({items: [{...row, result: 1}], total: 1})).toBe(false);
        expect(isProfileGamesPage({items: [row]})).toBe(true);
        expect(isProfileGamesPage({items: [row], total: '1'})).toBe(false);
        expect(isProfileGamesPage({total: 1})).toBe(false);
    });

    it('the rating chart points', () => {
        expect(isRatingHistory({points: [{game_id: 1, finished_at: '2026-12-01', rating: 1510, delta: 10}]})).toBe(true);
        expect(isRatingHistory({points: [{game_id: 1, rating: '1510', delta: 10}]})).toBe(false);
        expect(isRatingHistory([])).toBe(false);
    });

    it('the leaderboard rows', () => {
        expect(isLeaderboard([{rank: 1, username: 'Magnus', rating: 2100, avatar: null, sponsor: true, podium: 2}])).toBe(true);
        expect(isLeaderboard([{rank: 1, username: 'Magnus'}])).toBe(false);
        expect(isLeaderboard({rows: []})).toBe(false);
    });
});

describe('arena answers', () => {
    // As src/services/arena.py builds them: view() for the card, results() for the table, the page adds me.
    const card = {id: 3, schedule_key: null, format: 'arena', rounds: 0, current_round: 0, base_time_ms: 180000,
        increment_ms: 2000, starts_at: '2026-12-14T10:00:00+00:00', ends_at: '2026-12-14T11:00:00+00:00', status: 'running',
        open_games: 2, last_start_at: '2026-12-14T10:55:00+00:00', berserk: true, conference: null,
        opponent_conference: null, evening: false, division: 1, parent_id: null};
    const row = {place: 1, username: null, bot: false, score: 6, games: 3, wins: 3, fire: true, rating: 2100,
        performance: null, conference: 'central', sheet: [2, 2, 2], fire_sheet: [false, false, true], bye_points: [],
        berserks: 0};
    const me = {username: 'Ann', joined: true, waiting: false, withdrawn: false, current_game_id: null,
        division_arena_id: null, reminder: false, podium_place: null};

    it("the server's list and page fit, a new status word too", () => {
        expect(isArenaList({arenas: [{...card, players: 12}]})).toBe(true);
        expect(isArenaDetail({...card, standings: [row], summary: null, conferences: [], me, match: null})).toBe(true);
        expect(isArenaDetail({...card, status: 'paused', standings: [], me: null})).toBe(true);
        // A house bot's row has no place (task 39.48): the page must still read the table.
        expect(isArenaDetail({...card, standings: [{...row, place: null, bot: true}, row], me})).toBe(true);
    });

    it('a broken card, table row or player state does not', () => {
        expect(isArenaList({arenas: [{...card, starts_at: null}]})).toBe(false);
        expect(isArenaDetail({...card, standings: [{...row, score: 'six'}], me})).toBe(false);
        expect(isArenaDetail({...card, standings: [], me: {joined: 'yes', waiting: false}})).toBe(false);
        expect(isArenaDetail(card)).toBe(false);
    });

    it("a custom Swiss's tie-breaks are numbers by code (cold audit 16.12: the page renders them as they come)", () => {
        expect(isArenaDetail({...card, standings: [{...row, tiebreaks: {buchholz: 7.5, wins: 3}}], me})).toBe(true);
        expect(isArenaDetail({...card, standings: [{...row, tiebreaks: {buchholz: {x: 1}}}], me})).toBe(false);
        expect(isArenaDetail({...card, standings: [{...row, tiebreaks: [1, 2]}], me})).toBe(false);
    });
});

describe('simul answers', () => {
    // The shapes src/services/simuls.py builds: _card for the list, view for the page.
    const card = {id: 4, host: 'master', host_color: 'white', max_boards: 5, players: 1, status: 'open', is_host: false,
        joined: false};
    const page = {...card, entrants: ['friend', null], score: 0.5, finished_boards: 1, my_game_id: null,
        min_boards: 2, max_boards_allowed: 30, boards: [{game_id: 31, opponent: null, fen: '8/8/8/8/8/8/8/8 w - - 0 1',
            turn: 'white', status: 'finished', result: '1-0'}]};

    it('the server\'s list and page fit', () => {
        expect(isSimulList({simuls: [card], min_boards: 2, max_boards: 30})).toBe(true);
        expect(isSimulView(page)).toBe(true);
        expect(isSimulView({...page, status: 'running', my_game_id: 31})).toBe(true);
    });

    it('a broken card, board or score does not', () => {
        expect(isSimulList({simuls: [{...card, players: '1'}], min_boards: 2, max_boards: 30})).toBe(false);
        expect(isSimulList({simuls: [card]})).toBe(false);
        expect(isSimulView({...page, boards: [{...page.boards[0], game_id: null}]})).toBe(false);
        expect(isSimulView({...page, score: null})).toBe(false);
        expect(isSimulView({...page, entrants: undefined})).toBe(false);
    });
});

describe('custom tournament answers', () => {
    // The shape events._view builds: the card, its arena, and "me" for a signed-in viewer.
    const arena = {id: 40, status: 'scheduled', starts_at: '2026-12-20T18:00:00+00:00', ends_at: '2026-12-20T19:00:00+00:00',
        base_time_ms: 180000, increment_ms: 2000, format: 'swiss', rounds: 5, current_round: 0};
    const card = {id: 7, title: 'Club Friday', description: '', audience: 'open', max_players: 16, players: 3,
        organizer_id: 1, organizer: 'coach', checkin_minutes: 0, late_rounds: 0, round_gap_s: 0, next_round_at: null,
        cancelled: false, arena};
    const me = {joined: true, organizer: true, may_enter: false, needs_code: false, checked_in: false, withdrawn: false,
        skip_round: null, requested_byes: 0, removed: false, checkin_open: false};

    it('a visitor\'s card, a player\'s card, the organiser\'s card and a hidden organiser fit', () => {
        expect(isEventCard(card)).toBe(true);
        expect(isEventCard({...card, me, audience_ref: null, entry_code: 'ab12cd34'})).toBe(true);
        expect(isEventCard({...card, organizer: null, organizer_id: null, organizer_hidden: true})).toBe(true);
        expect(isEventList({events: [card, {...card, id: 8, me}]})).toBe(true);
    });

    it('a broken card, arena or own state does not', () => {
        expect(isEventCard({...card, players: '3'})).toBe(false);
        expect(isEventCard({...card, arena: {...arena, starts_at: null}})).toBe(false);
        expect(isEventCard({...card, me: {...me, skip_round: '2'}})).toBe(false);
        expect(isEventList({events: [{...card, title: null}]})).toBe(false);
    });
});

describe('league answers', () => {
    // The shapes league.table and league.team_view build, after kid_mode.mask_hidden_players.
    const row = {id: 3, name: 'Knights', members: 4, points: 12.5, place: 1};
    const team = {id: 3, name: 'Knights', season: '2026-12', points: 12.5, members: [
        {username: 'anna', points: 10, owner: true}, {username: null, points: 2.5, owner: false, hidden: true}]};

    it('the server\'s table, a team with a hidden child and no team fit', () => {
        expect(isLeagueTable({season: '2026-12', teams: [row, {...row, id: 4, place: 2}]})).toBe(true);
        expect(isLeagueTable({season: '2026-12', teams: []})).toBe(true);
        expect(isMyTeam({team})).toBe(true);
        expect(isMyTeam({team: null})).toBe(true);
    });

    it('a broken row, member or missing team key does not', () => {
        expect(isLeagueTable({season: '2026-12', teams: [{...row, place: null}]})).toBe(false);
        expect(isLeagueTable({teams: [row]})).toBe(false);
        expect(isMyTeam({team: {...team, members: [{username: 'anna', points: '10', owner: true}]}})).toBe(false);
        expect(isMyTeam({})).toBe(false);
    });
});

describe('isInbox', () => {
    const item = {id: 2, kind: 'challenge', payload: {from: 'magnus', code: 'abc123'}, created_at: '2026-11-15T10:00:00Z',
        read: false};

    it('the server\'s inbox, an unknown kind and an empty one fit', () => {
        expect(isInbox({unread: 1, items: [item, {...item, id: 1, kind: 'brand_new_kind', payload: {}, created_at: null}]}))
            .toBe(true);
        expect(isInbox({unread: 0, items: []})).toBe(true);
    });

    it('a missing list, a broken item or payload does not', () => {
        expect(isInbox({unread: 2})).toBe(false);
        expect(isInbox({unread: 1, items: [{...item, read: 'no'}]})).toBe(false);
        expect(isInbox({unread: 1, items: [{...item, payload: null}]})).toBe(false);
    });
});

describe('watch lists', () => {
    // The rows of GET /profile/games/live and GET /watch/bot-games.
    const live = {game_id: 9, white_id: 1, black_id: 2, white_username: 'anna', white_rating: 1500, black_username: 'bo',
        black_rating: 1490, white_bot: false, black_bot: true, is_rated: true, category: 'blitz', base_time_ms: 180000,
        increment_ms: 2000, state_version: 14, spectators_count: 3};
    const bot = {username: 'kosh', bot_id: 'morphy', player_color: 'black', fen: '8/8/8/8/8/8/8/8 w - - 0 1',
        last_move: 'e7e5', move_number: 2};

    it('the server\'s rows and empty lists fit', () => {
        expect(isLiveGameList([live])).toBe(true);
        expect(isLiveGameList([])).toBe(true);
        expect(isBotGameList([bot])).toBe(true);
    });

    it('a broken row or a non-list does not', () => {
        expect(isLiveGameList([{...live, spectators_count: null}])).toBe(false);
        expect(isLiveGameList({games: [live]})).toBe(false);
        expect(isBotGameList([{...bot, move_number: '2'}])).toBe(false);
    });
});

describe('lobby challenges', () => {
    // A row of GET /profile/matchmaking/queue (src/services/matchmaker.py get_queue_players) and the same row of a child
    // this viewer may not see (src/services/kid_mode.py: name and rating become null, "hidden" is set).
    const row = {user_id: 4, ticket: 'a1b2', username: 'anna', rating: 1500, min_rating: 0, max_rating: 4000,
        base_time_ms: 180000, increment_ms: 2000, category: 'blitz', rated: true};
    // Task 39.214a: a hidden child's row has no user id either; it keeps the ticket it is accepted by.
    const hidden = {...row, user_id: null, username: null, rating: null, min_rating: null, max_rating: null, hidden: true};

    it('a row without its ticket does not fit (task 39.214a): the lobby could not accept it', () => {
        const {ticket: _ticket, ...noTicket} = row;
        expect(isQueuePlayerList([noTicket])).toBe(false);
    });

    it('the server\'s rows, a hidden child\'s row and an empty list fit', () => {
        expect(isQueuePlayerList([row, hidden])).toBe(true);
        expect(isQueuePlayerList([])).toBe(true);
    });

    it('a row with the viewer\'s stakes fits (task 53.13); broken stakes do not', () => {
        expect(isQueuePlayerList([{...row, stakes: {win: 15, draw: 5, loss: -5}}, hidden])).toBe(true);
        expect(isQueuePlayerList([{...row, stakes: {win: 15, draw: 5}}])).toBe(false);
        expect(isQueuePlayerList([{...row, stakes: {win: '+15', draw: 5, loss: -5}}])).toBe(false);
    });

    it('a broken row or a non-list does not', () => {
        expect(isQueuePlayerList([{...row, base_time_ms: '180000'}])).toBe(false);
        expect(isQueuePlayerList({detail: 'x'})).toBe(false);
    });
});

describe('recordOf', () => {
    it('a map whose every value fits; an empty map; not an array, null or a map with a broken value', () => {
        const isScores = recordOf(isNumber);
        expect(isScores({quiet_path: 450, tail: 300})).toBe(true);
        expect(isScores({})).toBe(true);
        expect(isScores([450])).toBe(false);
        expect(isScores(null)).toBe(false);
        expect(isScores({quiet_path: '450'})).toBe(false);
    });
});
