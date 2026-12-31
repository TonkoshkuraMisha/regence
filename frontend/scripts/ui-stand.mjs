// --- FILE: frontend/scripts/ui-stand.mjs ---
// The UI stand (owner rule 9 "never worse than before": a visible change is compared by eye before it ships). It opens
// the built client (`npm run build && npx vite preview`) in Chromium with the API and the WebSocket replaced, puts a
// live game with a person and a chat on the board and saves a screenshot plus the measured boxes of the side column,
// the chat panel and its feed - no server, database or second player is needed. Run it on the old and the new build
// and put both pictures in the pull request.
//
// The picture is what a player's screen shows, pixel for pixel (owner, 25.12.2026): the browser is started at the real
// screen scale (--force-device-scale-factor) and the window size is set through the DevTools protocol keeping that scale.
// Playwright's own deviceScaleFactor option only emulates the scale: the page is painted at another size and resampled,
// so its pictures showed squares a pixel apart that the player's Chrome paints equal. The installed Chrome is used when
// there is one (--browser chromium takes Playwright's own), and the report names the browser and the scale it read. The
// report also lists every 8 by 8 board on the page with its squares in device pixels ("uneven": not all the same whole
// number). View a picture at its natural size on a screen of the same scale, or scaled by the viewer: it resamples too.
//
//   npx vite preview --host 127.0.0.1 --port 4173 --strictPort    (in one shell)
//   node scripts/ui-stand.mjs --out ../shots/after --tab chat      (in another; --tab moves|chat)
//
// Options: --base (default http://127.0.0.1:4173), --width/--height (CSS px, default the owner's window 1536x704),
// --scale (device pixel ratio, default 1.25), --browser (chrome|chromium, default chrome: the installed Chrome, Playwright's
// Chromium when there is none), --lang (uk|en, default uk), --wait (ms after opening the tab, default 4000:
// past the three-second start notice), --arena-over (the game belongs to an arena and ends by resignation once the board is
// up: the screen after an arena game, task 48.23; the shot is taken --wait ms after the end), --arena (the game belongs to a
// running arena and goes on: the tournament beside the board, owner request 19.12.2026; with --arena-over too the arena
// page GET /arenas/3 answers with a table, the player's score against the opponent and a chat), --path (default "/": another
// page opened during the live game), --click (data-testids clicked in order before the shot, comma-separated; cell:<square> clicks that square of a trainer's grid), --idle (no live game: the hall as a
// player sees it between games), --in-arena (the player is in a running arena), --hall (a busy hall: the activity
// calendar with a quarter of games, open challenges, games in progress with bots, three bot tournaments waiting and a
// running arena, whose page is --path /arenas/42 with house bots among the players, its top boards and the card of
// a player's games for any name (task 48.34), the data of /arenas, /conferences,
// /teams, /leaderboard and /watch, the Friends page at --path /friends, a club page at --path /clubs/7 and a conference match at --path /arenas/43, and the
// players' status dots - the two players of the live game are playing), --tournament (a tournament with bots where the player's game waits, at
// --path /tournaments/7; task 46.6), --skin (the site skin saved in the browser,
// config/siteSkin.ts: classic, calm, forest, ...; task 48.21), --profile (another player's profile with a year of games,
// rating histories, achievements and trophies at --path /profile/Kosh_from_Vorlon, task
// 44.2), --full (the whole page, not only the window: a catalogue of
// position cards, owner request of 24.12.2026), --done (lesson ids the player has completed, comma-separated, each with an
// optional exam result - tactics-pin:2/3: GET /learn/progress answers them, so the catalogues mark them), --started (lesson
// ids begun and not finished), --scroll (a data-testid scrolled to the top of the window before the shot: a section far down
// a page, such as the school's lessons, learn-course-tactics), --kid (the player is in kid mode: the pages that hide what the
// server refuses a child, task 39.171), --reviews (the endgame trainer's review schedule of task 53.2: exercise ids,
// comma-separated, an id alone due now, id+days coming back in that many days; an attempt is answered as the server answers
// a first one: due again tomorrow), --moves (board moves made before the
// clicks, from-to comma-separated, each by two clicks on its squares), --tablebase (the category POST /analysis/tablebase
// answers with no reply move: the endgame trainer's attempt ends there, a draw is a defence held, task 53.2), --people (a JSON
// file of "what people play" answers keyed "band/speed" - all/all, 2/blitz, ...: the explorer's `people` follows the
// request's filters, task 54.6; without it `people` is null, as on a server with no aggregate). The replaced answers are the minimum the game page reads at start (auth refresh, the
// profile, my-active, the lobby lists), the mating course overview of /learn/mates, what the Big Course of /learn/course reads
// (the steps done - the completed --done ids -, the topics with puzzles and the exam results, none passed), the club list and
// catalogue (two clubs whose membership waits for the guardian, task 39.173), a club the player coaches (/clubs/7), the invite
// page of a request that waits (/clubs/join/WAIT2345), the diagnostic exam's summary and a question of section F (/exam?test=F), the team league and no team of one's own, a Fischer setup of /chess960/new and one
// bot reply of /bots/move (task 48.35), a simul board the player hosts and its simul (/correspondence/5, task 48.36); every other API call gets an empty object.
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {parseArgs} from 'node:util';
import {chromium} from '@playwright/test';

const {values: opt} = parseArgs({options: {
    base: {type: 'string', default: 'http://127.0.0.1:4173'},
    out: {type: 'string', default: 'ui-stand'},
    tab: {type: 'string', default: 'chat'},
    width: {type: 'string', default: '1536'},
    height: {type: 'string', default: '704'},
    scale: {type: 'string', default: '1.25'},
    browser: {type: 'string', default: 'chrome'},
    lang: {type: 'string', default: 'uk'},
    wait: {type: 'string', default: '4000'},
    'arena-over': {type: 'boolean', default: false},
    arena: {type: 'boolean', default: false},
    path: {type: 'string', default: '/'},
    click: {type: 'string', default: ''},
    idle: {type: 'boolean', default: false},
    'in-arena': {type: 'boolean', default: false},
    hall: {type: 'boolean', default: false},
    tournament: {type: 'boolean', default: false},
    skin: {type: 'string', default: ''},
    profile: {type: 'boolean', default: false},
    full: {type: 'boolean', default: false},
    done: {type: 'string', default: ''},
    started: {type: 'string', default: ''},
    scroll: {type: 'string', default: ''},
    kid: {type: 'boolean', default: false},
    reviews: {type: 'string', default: ''},
    moves: {type: 'string', default: ''},
    tablebase: {type: 'string', default: ''},
    people: {type: 'string', default: ''},
}});
/** --done id[:score/total] and --started id: the rows of GET /learn/progress - completed (with the exam result if given) or begun. */
const PROGRESS = [
    ...opt.done.split(',').filter(Boolean).map((item) => {
        const [lesson_id, exam] = item.split(':');
        const [score, total] = exam ? exam.split('/').map(Number) : [null, null];
        return {lesson_id, step: 0, steps_total: 1, completed: true, exam_score: score, exam_total: total};
    }),
    ...opt.started.split(',').filter(Boolean).map((lesson_id) => ({lesson_id, step: 1, steps_total: 6, completed: false,
        exam_score: null, exam_total: null})),
];
/** --reviews id[+days]: GET /learn/endgame-reviews as the server sends it - the soonest first, an id alone due since yesterday. */
const REVIEW_ITEMS = opt.reviews.split(',').filter(Boolean).map((item) => {
    const [exercise_id, days] = item.split('+');
    const ahead = Number(days ?? 0);
    return {exercise_id, due_at: new Date(Date.now() + (ahead || -1) * 86_400_000).toISOString(), interval_days: ahead ? 7 : 1,
        due: !ahead};
}).sort((a, b) => a.due_at.localeCompare(b.due_at));
const REVIEWS = {items: REVIEW_ITEMS, due: REVIEW_ITEMS.filter((item) => item.due).length,
    next_due_at: REVIEW_ITEMS.find((item) => !item.due)?.due_at ?? null};
/** --hall: a quarter of game days ending today (the hall's activity calendar), a busy lobby and three waiting tournaments. */
const day = (back) => new Date(Date.now() - back * 86_400_000).toISOString().slice(0, 10);
const ACTIVITY = {from: day(364), to: day(0), today_games: 0, streak: 10, best_streak: 10,
    days: Array.from({length: 12}, (_, i) => ({day: day(i + 1), games: 3 + (i % 5) * 2, visited: true}))};
const LIVE = ['Queen', 'Rook', 'Knight', 'Pawn'].map((name, i) => ({game_id: 900 + i, white_username: `${name}Bot_E`,
    white_rating: 1500 + i * 40, black_username: `BishopBot_${'EFGH'[i]}`, black_rating: 1480 + i * 30, base_time_ms: 180_000,
    increment_ms: 2_000, spectators_count: i, is_rated: true, white_bot: true, black_bot: true, category: 'blitz'}));
/**
 * --hall: the lobby's challenges, each with what accepting would give the player (task 53.13): the stakes the server's
 * rating.rating_stakes gives for the player's blitz 1379 (40 games) against 1400, 1450 and 1500.
 */
const STAKES = [{win: 11, draw: 1, loss: -9}, {win: 12, draw: 2, loss: -8}, {win: 13, draw: 3, loss: -7}];
const QUEUE = ['Kosh_from_Vorlon', 'Morphy_fan', 'Tal1960'].map((username, i) => ({user_id: 10 + i, username,
    rating: 1400 + i * 50, base_time_ms: 180_000, increment_ms: 2_000, rated: true, category: 'blitz', stakes: STAKES[i]}));
const READY = [1883, 1911, 1870].map((year, i) => ({id: 50 + i, format: 'round_robin', size: 8, status: 'active',
    created_at: new Date().toISOString(), my_place: null, event_key: null, current_round: 2 + i, my_game_ready: true}));
/** --hall: the running arena the lobby announces (GET /arenas/current), as in the owner's report of 19.12. */
const HALL_ARENA = {id: 42, schedule_key: null, format: 'arena', status: 'running', base_time_ms: 180_000,
    increment_ms: 2_000, starts_at: new Date(Date.now() - 3_000_000).toISOString(),
    ends_at: new Date(Date.now() + 330_000).toISOString(), last_start_at: new Date(Date.now() + 30_000).toISOString(),
    players: 18};
/** --hall: the same arena's page (GET /arenas/42, open --path /arenas/42) with the player in it, and its chat. */
const ARENA_NAMES = ['Kosh_from_Vorlon', 'Morphy_fan', 'Tal1960', 'KarpovMisha356', 'Rubinstein_rook', 'Nimzo_lover',
    'Capa_endgame', 'Petrosian_wall', 'Botvinnik_plan', 'Alekhine_storm', 'Lasker_psych', 'Steinitz_old', 'Chigorin_fan',
    'Zukertort_1886', 'Andersen_gambit', 'Philidor_pawns', 'Paulsen_def', 'Reti_hyper'];
/** House bots play in the arenas (HOUSE_BOTS): unranked rows, no place and no status dot, among the people. */
const HOUSE_BOT_ROWS = ['QueenBot_C', 'KingBot_C', 'PawnBot_C'].map((username, i) => ({place: null, username, bot: true,
    score: 26 - i * 5, games: 4, wins: 3 - i, fire: i === 0, rating: 1740 + i * 130, performance: 1458 + i * 60,
    sheet: [2, 0, 2, 2].slice(0, 4 - i), fire_sheet: [false, false, false, false]}));
const HALL_ARENA_DETAIL = {...HALL_ARENA, berserk: true, tiebreaks: ['performance'],
    standings: ARENA_NAMES.map((username, i) => ({place: i + 1, username, score: 24 - i, games: 9 - (i % 4), wins: 7 - (i % 5),
        fire: i < 3, rating: 1720 - i * 18, performance: 1800 - i * 20, sheet: [2, 2, 0, 4, 2].slice(0, 5 - (i % 3)),
        fire_sheet: [false, true, false, true, false]}))
        .flatMap((row, i) => (i % 3 === 0 && HOUSE_BOT_ROWS[i / 3] ? [HOUSE_BOT_ROWS[i / 3], row] : [row])),
    summary: {players: 18, average_rating: 1560, games: 74, moves: 3120, white_wins: 31, black_wins: 28, draws: 15,
        berserk_rate: 0.12},
    me: {username: 'KarpovMisha356', joined: true, waiting: false, current_game_id: null}};
/** --hall: the arena's top boards (GET /arenas/42/boards, task 48.34): the leaders' games in progress, best first. */
const boardSide = (username, score, time_ms, bot = false) => ({username, bot, score, time_ms});
const HALL_ARENA_BOARDS = {boards: [
    {game_id: 9001, fen: 'r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4', last_move: 'g8f6', turn: 'white',
        state_version: 6, white: boardSide('Kosh_from_Vorlon', 24, 142_000), black: boardSide('QueenBot_C', 26, 151_000, true)},
    {game_id: 9002, fen: 'rnbqkb1r/pp2pppp/3p1n2/8/3NP3/8/PPP2PPP/RNBQKB1R w KQkq - 1 5', last_move: 'g8f6', turn: 'white',
        state_version: 8, white: boardSide('Morphy_fan', 23, 98_000), black: boardSide('Tal1960', 22, 120_000)},
    {game_id: 9003, fen: 'r2q1rk1/pp2bppp/2n1pn2/3p4/3P4/2NBPN2/PP3PPP/R2Q1RK1 b - - 3 10', last_move: 'e1g1', turn: 'black',
        state_version: 19, white: boardSide('Rubinstein_rook', 20, 61_000), black: boardSide('Nimzo_lover', 19, 74_000)},
]};
/** --hall: a player's games in the arena (GET /arenas/42/players/{name}, the card a click on a name opens, task 48.34). */
const HALL_PLAYER_GAMES = {username: 'Kosh_from_Vorlon', games: [
    {game_id: 8101, color: 'white', outcome: 'win', points: 2, berserk: false, opponent: {username: 'Tal1960', rating: 1684, bot: false}},
    {game_id: 8102, color: 'black', outcome: 'win', points: 2, berserk: true, opponent: {username: 'KingBot_C', rating: 1870, bot: true}},
    {game_id: 8103, color: 'white', outcome: 'draw', points: 2, berserk: false, opponent: {username: 'Morphy_fan', rating: 1702, bot: false}},
    {game_id: 8104, color: 'black', outcome: 'loss', points: 0, berserk: false, opponent: {username: 'Capa_endgame', rating: 1612, bot: false}},
    {game_id: 8105, color: 'white', outcome: 'win', points: 4, berserk: false, opponent: {username: 'Lasker_psych', rating: 1600, bot: false}},
    {game_id: 9001, color: 'white', outcome: null, points: null, berserk: false, opponent: {username: 'QueenBot_C', rating: 1740, bot: true}},
]};
const HALL_ARENA_CHAT = {can_write: true, lines: ARENA_NAMES.slice(0, 9).map((from, i) => ({id: String(i), from,
    text: ['gl all', 'берсерк!', 'nice game', 'ще одна', 'gg', 'хто на 3+2?', 'ok', 'дякую', 'вперед'][i],
    at: Math.floor(Date.now() / 1000) - (9 - i) * 60, mine: from === 'KarpovMisha356'}))};
/** --arena, --arena-over: the arena of the game on the board (GET /arenas/3) - the hall's table, the player fourth, the
 *  opponent leading, a won and a drawn game between them. */
const GAME_ARENA_DETAIL = {...HALL_ARENA_DETAIL, id: 3, me: {username: 'KarpovMisha356', joined: true, waiting: false,
    current_game_id: 77, versus: {username: 'Kosh_from_Vorlon', mine: 1.5, theirs: 0.5}}};
/** --hall: the players' status dots (GET /social/presence, task 44.1) - online, playing and offline in turn, keyed by the
 *  lower-case names the client asks. */
const PRESENCE = {players: Object.fromEntries(ARENA_NAMES.map((username, i) => [username.toLowerCase(),
    {status: ['online', 'playing', 'offline'][i % 3], game_id: i % 3 === 1 ? 900 + i : null}]))};
/** --hall: the players one follows (GET /social/following, the Friends page /friends of task 44.13) - six of the hall's
 *  players (not the viewer), every second one following back (a friend), with the status dots of PRESENCE and one's
 *  score against each (one never met). */
const FOLLOWING = {players: ARENA_NAMES.filter((name) => name !== 'KarpovMisha356').slice(0, 6).map((username, i) => ({username, online: i % 3 !== 2,
    blitz_rating: 1720 - i * 37, rapid_rating: 1680 - i * 29, friend: i % 2 === 0, podium: i === 0 ? 1 : null,
    score: {wins: [3, 0, 5, 1, 0, 2][i], draws: [1, 0, 2, 1, 0, 0][i], losses: [2, 0, 1, 3, 0, 2][i]}}))};
/** The opening explorer of /tools (POST /analysis/opening-explorer, task 54.4: the names in the reader's language) - the
 *  Najdorf after 5...a6 (--moves e2-e4,c7-c5,g1-f3,d7-d6,d2-d4,c5-d4,f3-d4,g8-f6,b1-c3,a7-a6 puts it on the board),
 *  whatever moves are sent. */
const EXPLORER = {fen: 'rnbqkb1r/1p2pppp/p2p1n2/8/3NP3/2N5/PPP2PPP/R1BQKB1R w KQkq - 0 6',
    opening: {eco: 'B90', name: 'Sicilian Defense: Najdorf Variation'},
    moves: [['c1e3', 'Be3', 4210, 'Sicilian Defense: Najdorf Variation, English Attack'],
        ['c1g5', 'Bg5', 2630, 'Sicilian Defense: Najdorf Variation'],
        ['f1e2', 'Be2', 1480, 'Sicilian Defense: Najdorf Variation, Opocensky Variation'],
        ['h2h3', 'h3', 960, 'Sicilian Defense: Najdorf Variation, Adams Attack'],
        ['f1c4', 'Bc4', 720, 'Sicilian Defense: Najdorf Variation, Lipnitsky Attack'],
        ['f2f4', 'f4', 540, 'Sicilian Defense: Najdorf Variation, Amsterdam Variation']].map(([uci, san, games, name], i) => ({
        uci, san, games, white_wins: Math.round(games * (0.38 - i * 0.01)), draws: Math.round(games * 0.3),
        black_wins: games - Math.round(games * (0.38 - i * 0.01)) - Math.round(games * 0.3), opening: {eco: 'B90', name}})),
    games: []};
/** --people: the answers of "what people play" by filter (task 54.6), or none. */
const PEOPLE = opt.people ? JSON.parse(readFileSync(opt.people, 'utf8')) : null;
/** The explorer's `people` for a request body: its band and speed filters pick the answer. */
function peopleFor(body) {
    if (!PEOPLE) return null;
    const request = body ? JSON.parse(body) : {};
    return PEOPLE[`${request.people_bands?.[0] ?? 'all'}/${request.people_speeds?.[0] ?? 'all'}`] ?? null;
}
/** --hall: a club's page (GET /clubs/7, open --path /clubs/7) seen by a student: classmates and one hidden child. */
const HALL_CLUB = {id: 7, name: 'Kyiv juniors', about: '', coach: 'Capa_endgame', students: 9, is_coach: false, listed: false,
    public: false, members: [...ARENA_NAMES.slice(0, 8), null], assignments: [], max_students: 60, max_items: 12};
/** --hall: a conference match's page (GET /arenas/43, open --path /arenas/43): the score and four boards. */
const HALL_MATCH_SEAT = (i, score) => ({username: ARENA_NAMES[i], rating: 1700 - i * 15, score});
const HALL_MATCH = {...HALL_ARENA, id: 43, format: 'match', conference: 'central', opponent_conference: 'western', rounds: 2,
    current_round: 2, standings: [], conferences: [], me: {joined: false, waiting: false, current_game_id: null},
    match: {home: 'central', guest: 'western', home_score: 2.5, guest_score: 1.5, home_players: 4, guest_players: 4,
        entry_open: false, boards: [0, 1, 2, 3].map((board) => ({board: board + 1, home: HALL_MATCH_SEAT(board * 2, [1, 0.5, 1, 0][board]),
            guest: HALL_MATCH_SEAT(board * 2 + 1, [0, 0.5, 0, 1][board])}))}};
/** --hall: games of players against bots for the Watch page (GET /watch/bot-games, open --path /watch). */
const BOT_GAMES = ARENA_NAMES.slice(0, 9).map((username, i) => ({username, bot_id: ['morphy', 'tal', 'capablanca'][i % 3],
    player_color: i % 2 ? 'black' : 'white', fen: 'r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4',
    last_move: 'g8f6', move_number: 4 + i}));
/** --hall: the list pages (owner request 19.12, scroll review): arenas, the arena league, conferences, teams, leaders. */
const at = (minutes) => new Date(Date.now() + minutes * 60_000).toISOString();
const CONTROLS = [[60_000, 0], [180_000, 2_000], [300_000, 0], [600_000, 0], [180_000, 0], [900_000, 10_000]];
const ARENA_LIST = Array.from({length: 14}, (_, i) => {
    const [base, inc] = CONTROLS[i % CONTROLS.length];
    const running = i < 4;
    return {id: 60 + i, schedule_key: `stand-${i}`, format: 'arena', status: running ? 'running' : 'scheduled',
        base_time_ms: base, increment_ms: inc, starts_at: at(running ? -20 : 15 * i), ends_at: at(running ? 25 : 15 * i + 45),
        players: running ? 12 + i * 3 : i, conference: ['central', 'western', 'northern', 'southern', 'eastern'][i % 5]};
});
const LEADER_NAMES = [...ARENA_NAMES, ...ARENA_NAMES.map((n) => `${n}_2`), ...ARENA_NAMES.map((n) => `${n}_3`)];
const ARENA_LEAGUE = {season: '2026-12', category: 'blitz', categories: ['bullet', 'blitz', 'rapid', 'classical'], players: 40,
    table: ARENA_NAMES.slice(0, 10).map((username, i) => ({place: i + 1, username, score: 90 - i * 7, best: 30 - i, arenas: 6 - (i % 3)})),
    me: null};
const CONFERENCES = {season: '2026-12', top_players: 10, min_players: 5, suggested_country: 'UA',
    table: ['eastern', 'central', 'western', 'northern', 'southern'].map((conference, i) => ({conference, score: 420 - i * 55, arenas: 18 - i})),
    matches: [], conferences: ['central', 'western', 'northern', 'southern', 'eastern'].map((key, i) => ({key,
        timezone: 'Europe/Kyiv', players: 40 - i * 5, open: true})),
    countries: {UA: 'eastern', PL: 'central', DE: 'central', ES: 'western', NO: 'northern', IT: 'southern'},
    me: {country: 'UA', conference: 'eastern', can_change: true}};
const TEAM_LEAGUE = {season: '2026-12', teams: ARENA_NAMES.map((name, i) => ({id: 80 + i, name: `${name.split('_')[0]} club`,
    members: 3 + (i % 4), points: 240 - i * 11, place: i + 1}))};
const MY_TEAM = {team: {id: 83, name: 'KarpovMisha club', season: '2026-12', points: 207,
    members: ARENA_NAMES.slice(0, 4).map((username, i) => ({username, points: 80 - i * 15, owner: i === 0}))}};
const LEADERS = LEADER_NAMES.slice(0, 50).map((username, i) => ({rank: i + 1, username, rating: 2350 - i * 14, avatar: null}));
/** --tournament: GET /tournaments/7 - a round robin with the player's game of round 1 waiting (open --path /tournaments/7). */
const seat = (n, kind, botKey, rating) => ({seat: n, kind, bot_key: botKey, user_id: kind === 'user' ? 1 : null,
    personality_name: null, rating, place: null, eliminated_round: null, config: null});
const tgame = (id, round, board, white, black, result = null) => ({id, round, board, stage: 'main', white_seat: white,
    black_seat: black, base_time_ms: 300_000, increment_ms: 2_000, result, game_id: result ? id + 100 : null});
const TOURNAMENT = {id: 7, format: 'round_robin', size: 4, status: 'active', base_time_ms: 300_000, increment_ms: 2_000,
    current_round: 1, created_at: new Date().toISOString(), finished_at: null, my_seat: 4, withdrawn: false,
    players: [seat(1, 'bot', 'morphy', 2150), seat(2, 'bot', 'anderssen', 2100), seat(3, 'bot', 'philidor', 1850),
        seat(4, 'user', null, 1379)],
    games: [tgame(1, 1, 1, 1, 4), tgame(2, 1, 2, 2, 3, '1-0'), tgame(3, 2, 1, 4, 3), tgame(4, 2, 2, 1, 2)],
    standings: [2, 1, 4, 3].map((n, i) => ({seat: n, points: i === 0 ? 1 : 0, head_to_head: 0, sonneborn_berger: 0,
        place: i + 1}))};
/** --in-arena: the player has joined a running arena (GET /arenas/mine names it; the pause warning, task 48.24). */
const MY_ARENA = {id: 41, schedule_key: null, format: 'arena', status: 'running', base_time_ms: 180_000, increment_ms: 2_000,
    starts_at: new Date(Date.now() - 600_000).toISOString(), ends_at: new Date(Date.now() + 3_000_000).toISOString(), players: 12};

const b64 = (o) => Buffer.from(JSON.stringify(o)).toString('base64url');
const TOKEN = `${b64({alg: 'HS256', typ: 'JWT'})}.${b64({sub: '1', exp: 9999999999})}.stand`;
const ME = {id: 1, username: 'KarpovMisha356', blitz_rating: 1379, bullet_rating: 1200, rapid_rating: 1200,
    classical_rating: 1200, kid_mode: opt.kid};
/** The club pages: the player coaches one club (/clubs/7) and studies in none; the catalogue is empty. */
const MY_CLUB = {id: 7, name: 'Kyiv juniors', about: 'Tuesdays and Thursdays', coach: 'KarpovMisha356', students: 2,
    is_coach: true, listed: false, public: false, members: ['Morphy_fan', 'Tal1960'], max_students: 60, max_items: 12,
    invite_code: 'ABCD2345', assignments: []};
/** Two clubs where the player's membership waits for the guardian's consent (task 39.173). */
const WAITING_CLUBS = [
    {id: 12, name: 'Lviv knights', about: 'Saturday mornings', coach: 'Morphy_fan', students: 8, is_coach: false, listed: false},
    {id: 13, name: 'Odesa sea school', about: '', coach: 'Tal1960', students: 14, is_coach: false, listed: true},
];
const MY_CLUBS = {coached: [MY_CLUB], joined: [], pending: WAITING_CLUBS, max_clubs: 5};
/** The invite page of a club whose request already waits for the guardian. */
const WAITING_PREVIEW = {...WAITING_CLUBS[0], joined: false, pending_guardian: true};
// A Fischer setup (No. 314, X-FEN as python-chess gives it) and one bot reply: a game against a bot in Chess960 on the
// main board (/play/960 --idle --click bot-start-white --moves e2-e4, task 48.35); the old 960 page reads the setup too.
const SETUP_960 = {number: 314, fen: 'nqrkbbrn/pppppppp/8/8/8/8/PPPPPPPP/NQRKBBRN w KQkq - 0 1', moves: [], sans: [], result: null,
    termination: null, bot_move: null, check: false};
const BOT_REPLY = {uci: 'a7a6', san: 'a6', fen_after: '', source: 'engine', comment: '', thinking_time_ms: 10};
// A simul board the player hosts (/correspondence/5 --idle, task 48.36): its game, a correspondence game with no deadline,
// and the simul with four boards, two of them waiting for the host.
const SIMUL_FEN = 'r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3';
const SIMUL_GAME = {id: 5, white: {id: 1, username: 'KarpovMisha356'}, black: {id: 2, username: 'Ostap'},
    moves: ['e2e4', 'e7e5', 'g1f3', 'b8c6'], fen: SIMUL_FEN, turn: 'white', my_color: 'white', my_turn: true,
    days_per_move: null, status: 'active', turn_deadline: null, draw_offer: null, result: null, termination: null,
    game_id: null, simul_id: 3};
const SIMUL = {id: 3, host: 'KarpovMisha356', host_color: 'white', max_boards: 4, players: 4, status: 'running',
    is_host: true, joined: false, entrants: [], score: 0.5, finished_boards: 1, my_game_id: null, boards: [
        {game_id: 5, opponent: 'Ostap', fen: SIMUL_FEN, turn: 'white', status: 'active', result: null},
        {game_id: 6, opponent: 'Marta', fen: 'rnbqkb1r/pppppppp/5n2/8/3P4/8/PPP1PPPP/RNBQKBNR w KQkq - 1 2', turn: 'white', status: 'active', result: null},
        {game_id: 7, opponent: 'Taras', fen: 'rnbqkbnr/pp1ppppp/8/2p5/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2', turn: 'black', status: 'active', result: null},
        {game_id: 8, opponent: 'Iryna', fen: 'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2', turn: 'white', status: 'finished', result: '1/2-1/2'},
    ]};
const GAME = {active: true, game_id: 77, color: 'white', state_version: 10, is_rated: true, fen: '',
    pgn: '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7',
    white_username: 'KarpovMisha356', white_rating: 1379, black_username: 'Kosh_from_Vorlon', black_rating: 1345,
    white_time_ms: 162000, black_time_ms: 137000, base_time_ms: 180000, increment_ms: 2000, opponent_id: 2,
    ...(opt['arena-over'] || opt.arena ? {arena_id: 3, berserk_allowed: true} : {})};
const LINES = ['Привіт', 'Як твої справи?', 'в мене все нормально а у вас', 'Теж добре, дякую', 'Цікаве відкриття',
    'Так, іспанка', 'Давно її граю', 'А я вчуся', 'Гарний хід', 'Дякую!', 'Скільки в тебе часу?', 'Майже три хвилини',
    'У мене менше', 'Удачі!'];
const HISTORY = LINES.map((text, i) => ({sender: i % 2 ? GAME.white_username : GAME.black_username, text,
    timestamp: 1796848000000 + i * 1000}));

/** --profile: another player's page (task 44.2) - Kosh_from_Vorlon, a club candidate master with a sponsor's mark, arena
 *  trophies, a provisional classical rating and no classical game yet. */
const PROFILE_NAME = 'Kosh_from_Vorlon';
const PROFILE = {id: 10, username: PROFILE_NAME, avatar: null, sponsor: true, podium: null, kid_mode: false,
    bullet_rating: 1684, blitz_rating: 1847, rapid_rating: 1912, classical_rating: 1200, provisional: ['classical'],
    created_at: '2026-03-02T10:00:00Z', title: 'candidate', ladder: {rating: 1420, games: 30, step: 14, total: 20},
    arena_trophies: {gold: 2, silver: 1, bronze: 3}};
const PROFILE_STATS = {total: 1034, wins: 571, draws: 118, losses: 345,
    rated_games: {bullet: 214, blitz: 502, rapid: 318, classical: 0}};
/** A rating line of `games` games ending at `end`: a drift of `step` a game with slow waves, one point per game, oldest
 *  first; each point's change is the step from the one before. */
const ratingLine = (games, end, step) => Array.from({length: games}, (_, i) => {
    const back = games - 1 - i;
    const rating = end - Math.round(back * step + 14 * Math.sin(back / 3));
    return {game_id: 5000 + i, finished_at: new Date(Date.now() - back * 3 * 3_600_000).toISOString(), rating,
        delta: 8, color: 'white', result: '1-0', kind: 'game'};
}).map((point, i, all) => ({...point, delta: i === 0 ? point.delta : point.rating - all[i - 1].rating}));
const RATING_LINES = {bullet: ratingLine(60, 1684, 1.1), blitz: ratingLine(80, 1847, 1.4), rapid: ratingLine(40, 1912, -0.4),
    classical: []};
const YEAR = {from: day(364), to: day(0), today_games: 2, streak: 6, best_streak: 18,
    days: Array.from({length: 365}, (_, i) => ({day: day(364 - i), games: (i * 37) % 11 < 4 ? 0 : (i * 13) % 7,
        visited: true}))};
const PROFILE_ACHIEVEMENTS = {title: 'candidate', achievements: [
    {code: 'first_game', target: 1, progress: 1, earned_at: '2026-03-02T12:00:00Z', new: false},
    {code: 'wins_10', target: 10, progress: 10, earned_at: '2026-03-09T12:00:00Z', new: false},
    {code: 'wins_100', target: 100, progress: 100, earned_at: '2026-05-21T12:00:00Z', new: false},
    {code: 'human_win', target: 1, progress: 1, earned_at: '2026-03-04T12:00:00Z', new: false}]};
const PROFILE_RELATION = {username: PROFILE_NAME, self: false, following: false, followed_by: true, friends: false,
    online: true, blocked: false};

/** The mating course overview (GET /puzzles/course/mates, task 48.31): the server's answer from the open puzzle database
 * of a dev install, where two patterns have no puzzles yet (their "soon" cards). */
const MATE_COURSE = {tasks: 10, exam_size: 10, exam_minutes: 10, constructions: [
    {code: 'back_rank_mate', available: 10, preview: {fen: '8/8/8/1P6/8/6pk/8/2r3K1 w - - 0 68', color: 'black'}},
    {code: 'corridor_mate', available: 10, preview: {fen: '6rk/p5p1/7R/P7/8/4p1P1/1Bn4P/6K1 b - - 0 36', color: 'white'}},
    {code: 'smothered_mate', available: 10, preview: {fen: '1Qb1kb1r/3ppppp/8/1N2P3/1p6/5N2/PP2nPPP/5RKR w k - 1 18', color: 'black'}},
    {code: 'arabian_mate', available: 10, preview: {fen: 'r4r1k/pp1b3R/3p1Np1/4p3/2B1P3/8/PPP2PP1/2K5 b - - 0 24', color: 'white'}},
    {code: 'anastasia_mate', available: 10, preview: {fen: 'r4r2/pbp1Nppk/np1p4/6pQ/4P3/P1qP4/2P4P/2KR1B1R b - - 3 18', color: 'white'}},
    {code: 'hook_mate', available: 10, preview: {fen: 'rn3r2/5pkR/1q2pNp1/p2pP1P1/b1pP4/2P5/1P3PP1/R1B1K3 b Q - 0 24', color: 'white'}},
    {code: 'epaulette_mate', available: 10, preview: {fen: '5rkr/ppp1R3/6Qp/2bP2p1/7P/6q1/PP2RPP1/6K1 b - - 5 27', color: 'white'}},
    {code: 'dovetail_mate', available: 10, preview: {fen: 'r1b2rk1/pppp1ppp/8/8/3bP1P1/2NP2KP/PPP1Nq2/R2Q1B1R w - - 3 14', color: 'black'}},
    {code: 'queen_kiss_mate', available: 10, preview: {fen: 'r4rk1/5pb1/p2p3p/3P3N/4P1Q1/Pp1P1N2/1q3PP1/K6R w - - 0 28', color: 'black'}},
    {code: 'opera_mate', available: 10, preview: {fen: '6k1/pp4Np/3Q4/2p3p1/2P5/1P2P1Pb/P2R3P/5rK1 w - - 0 30', color: 'black'}},
    {code: 'boden_mate', available: 10, preview: {fen: 'rnbqk1nr/pppp1ppp/4p3/8/5PPb/8/PPPPP2P/RNBQKBNR w KQkq - 1 4', color: 'black'}},
    {code: 'double_bishop_mate', available: 10, preview: {fen: '2kr2n1/B1pbq3/Bp1p1p2/3P4/4P3/2N2R2/PPP5/2K4N b - - 1 21', color: 'white'}},
    {code: 'legal_mate', available: 0, preview: null},
    {code: 'greco_mate', available: 10, preview: {fen: '6k1/1r3p2/3B2pp/2pP3q/1P1bPP2/r5P1/2QN2P1/4RR1K w - - 1 29', color: 'black'}},
    {code: 'damiano_mate', available: 10, preview: {fen: '8/8/8/6p1/2p2q1p/6kQ/6P1/6K1 b - - 11 68', color: 'white'}},
    {code: 'lolli_mate', available: 10, preview: {fen: '6kr/r2q1pQ1/2p1bPp1/1p5p/2nP1B2/p1P4P/2B2RP1/5RK1 b - - 7 38', color: 'white'}},
    {code: 'pillsbury_mate', available: 0, preview: null},
    {code: 'morphy_mate', available: 10, preview: {fen: 'r3k1r1/5p1p/p3pQ2/1pq5/8/3B4/PPP3bP/R4R1K w q - 0 20', color: 'black'}},
    {code: 'blackburne_mate', available: 10, preview: {fen: 'rn1q1rk1/p1ppb2B/1p2p3/4B1N1/3P2p1/2P1P2P/PP1K1P2/R2Q3b b - - 0 13', color: 'white'}},
    {code: 'vukovic_mate', available: 10, preview: {fen: '8/8/3p2p1/P1p5/8/1R3nk1/1P3r2/2R2K2 w - - 9 48', color: 'black'}},
]};

// The puzzle page (task 48.31, step 8): a solver profile with a rating history, newest first, so the page shows its
// rating chart and history (the page read the empty answer and fell over on profile.history), and a slice of the real
// theme registry - the first fourteen top-level themes of src/services/themes.py on 25.12.2026 - for the rated mode's
// theme list.
const PUZZLE_PROFILE = {rating: 1612, games: 148, streak: 4, best: {'3': 18, '5': 27}, history: [
    {puzzle_id: 51234, puzzle_rating: 1650, solved: true, hints_used: 0, rating_after: 1612, created_at: '2026-12-25T18:40:00Z'},
    {puzzle_id: 50877, puzzle_rating: 1590, solved: true, hints_used: 0, rating_after: 1604, created_at: '2026-12-25T18:31:00Z'},
    {puzzle_id: 49621, puzzle_rating: 1702, solved: false, hints_used: 1, rating_after: 1597, created_at: '2026-12-25T18:22:00Z'},
    {puzzle_id: 48110, puzzle_rating: 1555, solved: true, hints_used: 0, rating_after: 1606, created_at: '2026-12-24T20:14:00Z'},
    {puzzle_id: 47302, puzzle_rating: 1620, solved: true, hints_used: 0, rating_after: 1599, created_at: '2026-12-24T20:05:00Z'},
    {puzzle_id: 46988, puzzle_rating: 1580, solved: false, hints_used: 0, rating_after: 1590, created_at: '2026-12-24T19:57:00Z'},
    {puzzle_id: 45411, puzzle_rating: 1530, solved: true, hints_used: 0, rating_after: 1599, created_at: '2026-12-23T17:48:00Z'},
    {puzzle_id: 44075, puzzle_rating: 1610, solved: true, hints_used: 1, rating_after: 1592, created_at: '2026-12-23T17:39:00Z'},
    {puzzle_id: 43320, puzzle_rating: 1495, solved: true, hints_used: 0, rating_after: 1587, created_at: '2026-12-22T21:10:00Z'},
    {puzzle_id: 42218, puzzle_rating: 1640, solved: false, hints_used: 0, rating_after: 1581, created_at: '2026-12-22T21:02:00Z'},
    {puzzle_id: 41007, puzzle_rating: 1520, solved: true, hints_used: 0, rating_after: 1590, created_at: '2026-12-21T16:30:00Z'},
    {puzzle_id: 40155, puzzle_rating: 1575, solved: true, hints_used: 0, rating_after: 1583, created_at: '2026-12-21T16:21:00Z'},
    {puzzle_id: 39042, puzzle_rating: 1600, solved: false, hints_used: 1, rating_after: 1576, created_at: '2026-12-20T15:12:00Z'},
    {puzzle_id: 38200, puzzle_rating: 1480, solved: true, hints_used: 0, rating_after: 1585, created_at: '2026-12-20T15:03:00Z'},
]};
const THEMES = {sections: ['A', 'B', 'C'], themes: [
    {code: 'fork', section: 'A', parent: null, sources: ['D', 'L'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'double_attack', section: 'A', parent: null, sources: ['D', 'M'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'pin', section: 'B', parent: null, sources: ['D', 'L'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'skewer', section: 'B', parent: null, sources: ['D', 'L'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'x_ray', section: 'B', parent: null, sources: ['D', 'L'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'discovered_attack', section: 'B', parent: null, sources: ['D', 'L'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'battery', section: 'B', parent: null, sources: ['D'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'remove_defender', section: 'C', parent: null, sources: ['D', 'L'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'deflection', section: 'C', parent: null, sources: ['D', 'L'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'decoy', section: 'C', parent: null, sources: ['D', 'L'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'overload', section: 'C', parent: null, sources: ['D'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'interference', section: 'C', parent: null, sources: ['D', 'L'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'clearance', section: 'C', parent: null, sources: ['L', 'M'], minimums: [25, 25, 20, 15], goal: null},
    {code: 'intermezzo', section: 'C', parent: null, sources: ['L'], minimums: [25, 25, 20, 15], goal: null},
]};
// The positions of the puzzle page's mode cards (/puzzles/previews): what the server sends on the dev database on
// 25.12.2026 - the daily puzzle, the "fork" showcase and the draw showcase after the opponent's first move, a generator
// exercise (mate in one with the bishop), the first "What is threatened?" drill - and an opening mistake for "My mistakes".
const PUZZLE_PREVIEWS = {previews: {
    daily: {fen: '8/8/4k3/2p4p/2b1P2P/1P2K3/8/8 w - - 0 42', color: 'white'},
    themes: {fen: '8/1p2Ppk1/5qp1/2P5/8/7P/6PK/8 w - - 0 39', color: 'white'},
    save: {fen: 'r2qk1r1/1pp1npbp/p1n1p2B/3pP2p/3P4/2PB1N1P/PP3P2/RN1QK1R1 b Qq - 3 12', color: 'black'},
    drills: {fen: '4rkn1/8/6K1/8/3B4/8/4Q3/8 w - - 0 1', color: 'white'},
    defense: {fen: '8/8/4p3/5pp1/3P3p/1p2NPk1/1P2K1P1/8 w - - 2 44', color: 'white'},
    personal: {fen: 'r1bqkbnr/pppp1ppp/8/4p3/2BnP3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4', color: 'white'},
}};

// The real scale: the browser starts at it, and the viewport is set keeping it (deviceScaleFactor 0 = the real one).
const launchArgs = [`--force-device-scale-factor=${opt.scale}`, `--window-size=${opt.width},${Number(opt.height) + 200}`];
let browserName = opt.browser;
const browser = await (opt.browser === 'chrome'
    ? chromium.launch({channel: 'chrome', args: launchArgs}).catch(() => {
        browserName = 'chromium';
        return chromium.launch({args: launchArgs});
    })
    : chromium.launch({args: launchArgs}));
const context = await browser.newContext({viewport: null});
const page = await context.newPage();
await (await context.newCDPSession(page)).send('Emulation.setDeviceMetricsOverride',
    {width: Number(opt.width), height: Number(opt.height), deviceScaleFactor: 0, mobile: false});
await page.addInitScript((lang) => localStorage.setItem('regence_language', lang), opt.lang);
if (opt.skin) await page.addInitScript((skin) => localStorage.setItem('regence_site_skin', skin), opt.skin);
// A rated puzzle (--path /puzzles --click puzzle-next, task 48.40): an Italian game after the opponent's first move.
const PUZZLE = {id: 7101, fen: 'r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/3P1N2/PPP2PPP/RNBQK2R b KQkq - 0 5', first_move: 'd7d6',
    rating: 1460, themes: ['fork'], color: 'white', solution_length: 2};
// The puzzle books (--path /puzzles/books and /puzzles/books/mate_in_2, task 48.45): the 13 books with sizes of the
// shipped data/puzzles/books.csv.gz and some progress, and one mate in two of the book, after Black's setup move.
const BOOK_SIZES = {mate_in_1: 180, attack_and_defence: 150, pawn_promotion: 30, double_attack: 73, mate_threat: 36,
    opening_traps: 63, mate_in_2: 174, tactical_methods: 324, stalemate_rescue: 12, masters_moves: 239, endgame: 148,
    masters_combinations: 120, masterpieces: 11};
const BOOK_SOLVED = {mate_in_1: 180, attack_and_defence: 41, mate_in_2: 12};
/** The study lobby (--path /study, task 39.240): the player's club materials, how many of the cap, each deletable. */
const STUDY_MATERIALS = {materials: [{id: 3, title: 'Sicilian: the Najdorf plans', created_at: '2026-12-30T18:00:00+00:00'},
    {id: 2, title: 'Rook endings: Lucena and Philidor', created_at: '2026-12-28T18:00:00+00:00'},
    {id: 1, title: 'Club evening: tactics review', created_at: '2026-12-21T18:00:00+00:00'}], max: 100};
const PUZZLE_BOOKS = {books: Object.entries(BOOK_SIZES).map(([code, total]) => ({code, total, solved: BOOK_SOLVED[code] ?? 0,
    next: (BOOK_SOLVED[code] ?? 0) >= total ? null : BOOK_SOLVED[code] ?? 0}))};
const BOOK_TASK = {id: 9101, fen: '4B3/8/4Q3/3NpN2/8/3k4/8/4K3 b - - 0 1', first_move: 'd3e4', rating: 1550,
    themes: ['mate_in_2'], goal: 'mate', color: 'white', solution_length: 2, book: 'mate_in_2', index: 12, total: 174,
    solved_before: false};
// The diagnostic exam (--path '/exam?test=F', task 48.40): the summary and one question of section F - the position of
// the owner's screenshot of 27.12.2026.
const EXAM_SUMMARY = {tests: ['F'], results: {}, overall: null, level: null, passed: 0, of: 1};
const EXAM_QUESTIONS = {section: 'F', time_limit_s: null, questions: [
    {id: 1, fen: 'r5kr/p3pp1p/6pP/1p3q2/8/8/PP1Q1PP1/2KR3R w - - 0 1', color: 'white', previous_move: 'd5f5'}]};
// A finished game for the game viewer (--path /game/77, task 48.40): the Opera game of 1858; no engine review is stored,
// so the viewer offers to run one.
const VIEWER_PGN = `[Event "Paris"]
[Date "1858.??.??"]
[White "Morphy, Paul"]
[Black "Duke Karl and Count Isouard"]
[Result "1-0"]

1. e4 e5 2. Nf3 d6 3. d4 Bg4 4. dxe5 Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 7. Qb3 Qe7 8. Nc3 c6 9. Bg5 b5 10. Nxb5 cxb5
11. Bxb5+ Nbd7 12. O-O-O Rd8 13. Rxd7 Rxd7 14. Rd1 Qe6 15. Bxd7+ Nxd7 16. Qb8+ Nxb8 17. Rd8# 1-0`;
await page.route('**/api/v1/**', (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api/v1', '');
    const answers = {
        '/chess960/new': SETUP_960, '/bots/move': BOT_REPLY, '/correspondence/games/5': SIMUL_GAME, '/simuls/3': SIMUL,
        '/auth/refresh': {access_token: TOKEN}, '/auth/ws-ticket': {ticket: 'stand'}, '/profile/me': ME,
        '/profile/games/my-active': opt.idle ? {active: false} : GAME, '/profile/matchmaking/queue': [],
        '/profile/games/live': opt.hall ? LIVE : [], '/arenas/mine': {arena: opt['in-arena'] ? MY_ARENA : null},
        '/puzzles/course/mates': MATE_COURSE, '/puzzles/books': PUZZLE_BOOKS, '/study/materials': STUDY_MATERIALS, '/puzzles/books/mate_in_2/12': BOOK_TASK, '/puzzles/me': PUZZLE_PROFILE, '/puzzles/previews': PUZZLE_PREVIEWS, '/puzzles/next': PUZZLE, '/puzzles/daily': PUZZLE, '/themes': THEMES,
        '/clubs': MY_CLUBS, '/clubs/catalog': {clubs: []}, '/clubs/7': MY_CLUB, '/clubs/join/WAIT2345': WAITING_PREVIEW,
        '/clubs/7/progress': {club_id: 7, active_days: 30, students: []},
        '/teams/league': TEAM_LEAGUE, '/teams/mine': {team: null},
        '/learn/progress': PROGRESS,
        '/exam': EXAM_SUMMARY, '/exam/F/questions': EXAM_QUESTIONS,
        '/learn/endgame-reviews': REVIEWS,
        '/learn/course-progress': {lessons: PROGRESS.filter((row) => row.completed).map((row) => row.lesson_id), themes: [],
            trainers: [], exams: {}},
        '/puzzles/training': {window: 10, pass: 8, themes: []},
        // Two personal records, so the trainers list shows its record line (task 48.31, step 7).
        '/analysis/opening-explorer': {...EXPLORER, people: peopleFor(route.request().postData())}, '/repertoires': {repertoires: []},
        '/trainers/records': {records: {quiet_path: {best: 450, max_level: 3, attempts: 4}, calc_square: {best: 90, max_level: 1, attempts: 2}}},
        ...(opt.hall ? {'/profile/matchmaking/queue': QUEUE, '/tournaments': READY, '/arenas/current': {arena: HALL_ARENA},
            '/arenas/42': HALL_ARENA_DETAIL, '/watch/bot-games': BOT_GAMES,
            '/arenas': {arenas: [HALL_ARENA, ...ARENA_LIST]}, '/arenas/league': ARENA_LEAGUE, '/conferences': CONFERENCES,
            '/teams/league': TEAM_LEAGUE, '/teams/mine': MY_TEAM, '/profile/leaderboard': LEADERS, '/arenas/42/chat': HALL_ARENA_CHAT,
            '/arenas/42/boards': HALL_ARENA_BOARDS,
            '/clubs/7': HALL_CLUB, '/arenas/43': HALL_MATCH, '/social/following': FOLLOWING,
            // The two players of the live game on the board are playing it.
            '/social/presence': opt.idle ? PRESENCE : {players: {...PRESENCE.players,
                ...Object.fromEntries([GAME.white_username, GAME.black_username].map((name) => [name.toLowerCase(),
                    {status: 'playing', game_id: GAME.game_id}]))}}} : {}),
        ...(opt.tournament ? {'/tournaments/7': TOURNAMENT} : {}),
        ...(opt.tablebase ? {'/analysis/tablebase': {category: opt.tablebase, dtm: 0, dtz: 0, best: null}} : {}),
        ...(opt.profile ? {[`/profile/${PROFILE_NAME}`]: PROFILE, [`/profile/${PROFILE_NAME}/stats`]: PROFILE_STATS,
            [`/profile/${PROFILE_NAME}/activity`]: YEAR, [`/profile/${PROFILE_NAME}/achievements`]: PROFILE_ACHIEVEMENTS,
            [`/profile/${PROFILE_NAME}/games`]: {items: [], total: 0}, [`/social/relation/${PROFILE_NAME}`]: PROFILE_RELATION,
            [`/feed/user/${PROFILE_NAME}`]: {posts: [], page: 0},
            '/social/presence': {players: {[PROFILE_NAME.toLowerCase()]: {status: 'online', game_id: null}}}} : {}),
        ...(opt['arena-over'] || opt.arena ? {'/arenas/3': GAME_ARENA_DETAIL, '/arenas/3/chat': HALL_ARENA_CHAT} : {}),
    };
    if (opt.profile && path === `/profile/${PROFILE_NAME}/rating-history`) {
        const query = new URL(route.request().url()).searchParams;
        const points = RATING_LINES[query.get('category') ?? 'blitz'].slice(-Number(query.get('limit') ?? 200));
        return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({points})});
    }
    if (path === '/profile/games/ref/77') {
        return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({id: 77, public_id: null})});
    }
    if (path === '/profile/games/77/pgn') {
        return route.fulfill({status: 200, contentType: 'text/plain', body: VIEWER_PGN});
    }
    if (path === '/analysis/game/77') return route.fulfill({status: 404, contentType: 'application/json', body: '{}'});
    const viewerSide = {'/repertoires/game/77/deviations': {color: 'white', results: []}, '/guess/game/77': {positions: []},
        '/puzzles/personal/game/77': {game_id: 77, plies: []}}[path];
    if (viewerSide) return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(viewerSide)});
    if (path.startsWith('/learn/endgame-reviews/')) {
        return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({exercise_id: path.split('/').pop(),
            due_at: new Date(Date.now() + 86_400_000).toISOString(), interval_days: 1, due: false})});
    }
    if (opt.hall && path.startsWith('/arenas/42/players/')) {     // any name opens the same card of games
        const username = decodeURIComponent(path.split('/').pop());
        return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({...HALL_PLAYER_GAMES, username})});
    }
    if (opt.hall && path.endsWith('/activity')) {
        return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(ACTIVITY)});
    }
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(answers[path] ?? {})});
});
let socket = null;
await page.routeWebSocket(/\/ws\//, (ws) => {
    socket = ws;
    ws.onMessage((raw) => {
        if (JSON.parse(String(raw)).action === 'chat_history') {
            ws.send(JSON.stringify({event: 'chat_history', game_id: GAME.game_id, messages: HISTORY}));
        }
    });
});
await page.goto(`${opt.base}${opt.path}`);
// --path other than the board: the page with the live game still on (the bar "your game is on", task 48.24).
if (opt.path === '/' && opt.idle) {
    await page.locator('[data-square="e2"] img').waitFor({timeout: 20000});
} else if (opt.path === '/') {
    await page.locator('[data-square="e4"] img').waitFor({timeout: 20000});
    await page.getByTestId(`side-tab-${opt.tab}`).click();
}
if (opt['arena-over']) {
    await page.waitForTimeout(1000);
    socket?.send(JSON.stringify({event: 'game_over', game_id: GAME.game_id, result: '1-0', reason: 'resignation',
        white_delta: 0, black_delta: 0}));
}
// --moves from-to[,from-to...]: moves on the board, each a click on the piece and one on its square, as a player makes it.
for (const move of opt.moves.split(',').filter(Boolean)) {
    for (const square of move.split('-')) {
        await page.locator(`[data-square="${square}"]`).first().click();
        await page.waitForTimeout(300);
    }
}
// --click <data-testid>[,<data-testid>...]: clicks before the shot, in order (an open menu, a dialog and its steps). An item
// cell:<square> clicks a square of a trainer's grid ([data-cell], the board puzzles of components/trainers: task 49.6);
// nth:<index>:<data-testid> clicks one of several elements with that test id, counted from 0 (a name in a table).
for (const item of opt.click.split(',').filter(Boolean)) {
    const nth = /^nth:(\d+):(.+)$/.exec(item);
    const target = item.startsWith('cell:') ? page.locator(`[data-cell="${item.slice('cell:'.length)}"]`).first()
        : nth ? page.getByTestId(nth[2]).nth(Number(nth[1])) : page.getByTestId(item);
    await target.click();
    await page.waitForTimeout(300);
}
await page.waitForTimeout(Number(opt.wait));
if (opt.scroll) {
    await page.getByTestId(opt.scroll).evaluate((el) => el.scrollIntoView({block: 'start'}));
    await page.waitForTimeout(500);
}

mkdirSync(opt.out, {recursive: true});
await page.screenshot({path: `${opt.out}/page.png`, fullPage: opt.full});
const box = (selector) => page.locator(selector).first().boundingBox({timeout: 2000}).catch(() => null);
// Every 8 by 8 board: its squares' layout boxes in device pixels (the grid's items; an overlay is positioned absolutely),
// and where it is in the saved picture, in device pixels (the whole page from its top with --full, else the window).
const boards = await page.$$eval('.grid-cols-8.grid-rows-8', (grids, full) => grids.map((grid) => {
    const squares = Array.from(grid.children).filter((child) => !['absolute', 'fixed'].includes(getComputedStyle(child).position));
    const sizes = squares.flatMap((square) => {
        const rect = square.getBoundingClientRect();
        return [rect.width * devicePixelRatio, rect.height * devicePixelRatio];
    });
    const uneven = sizes.some((size) => Math.abs(size - Math.round(size)) > 0.05 || Math.abs(size - sizes[0]) > 0.05);
    const box = grid.getBoundingClientRect();
    const rect = [box.left + (full ? scrollX : 0), box.top + (full ? scrollY : 0), box.width, box.height]
        .map((value) => Number((value * devicePixelRatio).toFixed(2)));
    return {squares: squares.length, squareDevicePx: Number((sizes[0] ?? 0).toFixed(3)), uneven, rect};
}), opt.full);
const report = {
    window: {width: Number(opt.width), height: Number(opt.height), scale: Number(opt.scale),
        devicePixelRatio: await page.evaluate(() => devicePixelRatio), browser: browserName},
    boards,
    sideColumn: await box('[data-testid="side-column"]'),
    chatPanel: await box('[data-testid="game-chat-panel"]'),
    chatFeed: await box('[data-testid="game-chat-feed"]'),
};
writeFileSync(`${opt.out}/boxes.json`, JSON.stringify(report, null, 2));
// A picture at another scale than asked is not what the player sees: say so loudly (a browser that ignored the flag).
if (Math.abs(report.window.devicePixelRatio - Number(opt.scale)) > 0.001) {
    console.warn(`ui-stand: the page runs at ${report.window.devicePixelRatio}, not the --scale ${opt.scale} asked (${browserName})`);
}
console.log(JSON.stringify(report));
await browser.close();
