// --- FILE: frontend/scripts/ui-stand.mjs ---
// The UI stand (owner rule 9 "never worse than before": a visible change is compared by eye before it ships). It opens
// the built client (`npm run build && npx vite preview`) in Chromium with the API and the WebSocket replaced, puts a
// live game with a person and a chat on the board and saves a screenshot plus the measured boxes of the side column,
// the chat panel and its feed - no server, database or second player is needed. Run it on the old and the new build
// and put both pictures in the pull request.
//
//   npx vite preview --host 127.0.0.1 --port 4173 --strictPort    (in one shell)
//   node scripts/ui-stand.mjs --out ../shots/after --tab chat      (in another; --tab moves|chat)
//
// Options: --base (default http://127.0.0.1:4173), --width/--height (CSS px, default the owner's window 1536x704),
// --scale (device pixel ratio, default 1.25), --lang (uk|en, default uk), --wait (ms after opening the tab, default 4000:
// past the three-second start notice), --arena-over (the game belongs to an arena and ends by resignation once the board is
// up: the screen after an arena game, task 48.23; the shot is taken --wait ms after the end), --arena (the game belongs to a
// running arena and goes on: the tournament beside the board, owner request 19.12.2026; with --arena-over too the arena
// page GET /arenas/3 answers with a table, the player's score against the opponent and a chat), --path (default "/": another
// page opened during the live game), --click (data-testids clicked in order before the shot, comma-separated), --idle (no live game: the hall as a
// player sees it between games), --in-arena (the player is in a running arena), --hall (a busy hall: the activity
// calendar with a quarter of games, open challenges, games in progress with bots, three bot tournaments waiting and a
// running arena, whose page is --path /arenas/42 with house bots among the players, the data of /arenas, /conferences,
// /teams, /leaderboard and /watch, and the players' status dots), --tournament (a tournament with bots where the player's game waits, at
// --path /tournaments/7; task 46.6), --skin (the site skin saved in the browser,
// config/siteSkin.ts: classic, calm, forest, ...; task 48.21), --profile (another player's profile with a year of games,
// rating histories, achievements and trophies at --path /profile/Kosh_from_Vorlon, ?look=new for its new header, task
// 44.2), --full (the whole page in the shot, not only the window). The replaced answers are the minimum the game page reads at start
// (auth refresh, the profile, my-active, the lobby lists); every other API call gets an empty object.
import {mkdirSync, writeFileSync} from 'node:fs';
import {parseArgs} from 'node:util';
import {chromium} from '@playwright/test';

const {values: opt} = parseArgs({options: {
    base: {type: 'string', default: 'http://127.0.0.1:4173'},
    out: {type: 'string', default: 'ui-stand'},
    tab: {type: 'string', default: 'chat'},
    width: {type: 'string', default: '1536'},
    height: {type: 'string', default: '704'},
    scale: {type: 'string', default: '1.25'},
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
}});
/** --hall: a quarter of game days ending today (the hall's activity calendar), a busy lobby and three waiting tournaments. */
const day = (back) => new Date(Date.now() - back * 86_400_000).toISOString().slice(0, 10);
const ACTIVITY = {from: day(364), to: day(0), today_games: 0, streak: 10, best_streak: 10,
    days: Array.from({length: 12}, (_, i) => ({day: day(i + 1), games: 3 + (i % 5) * 2, visited: true}))};
const LIVE = ['Queen', 'Rook', 'Knight', 'Pawn'].map((name, i) => ({game_id: 900 + i, white_username: `${name}Bot_E`,
    white_rating: 1500 + i * 40, black_username: `BishopBot_${'EFGH'[i]}`, black_rating: 1480 + i * 30, base_time_ms: 180_000,
    increment_ms: 2_000, spectators_count: i, is_rated: true, white_bot: true, black_bot: true, category: 'blitz'}));
const QUEUE = ['Kosh_from_Vorlon', 'Morphy_fan', 'Tal1960'].map((username, i) => ({user_id: 10 + i, username,
    rating: 1400 + i * 50, base_time_ms: 180_000, increment_ms: 2_000, rated: true, category: 'blitz'}));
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
    classical_rating: 1200, kid_mode: false};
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

const browser = await chromium.launch();
const context = await browser.newContext({viewport: {width: Number(opt.width), height: Number(opt.height)},
    deviceScaleFactor: Number(opt.scale)});
const page = await context.newPage();
await page.addInitScript((lang) => localStorage.setItem('regence_language', lang), opt.lang);
if (opt.skin) await page.addInitScript((skin) => localStorage.setItem('regence_site_skin', skin), opt.skin);
await page.route('**/api/v1/**', (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api/v1', '');
    const answers = {
        '/auth/refresh': {access_token: TOKEN}, '/auth/ws-ticket': {ticket: 'stand'}, '/profile/me': ME,
        '/profile/games/my-active': opt.idle ? {active: false} : GAME, '/profile/matchmaking/queue': [],
        '/profile/games/live': opt.hall ? LIVE : [], '/arenas/mine': {arena: opt['in-arena'] ? MY_ARENA : null},
        '/learn/progress': [],
        ...(opt.hall ? {'/profile/matchmaking/queue': QUEUE, '/tournaments': READY, '/arenas/current': {arena: HALL_ARENA},
            '/arenas/42': HALL_ARENA_DETAIL, '/watch/bot-games': BOT_GAMES,
            '/arenas': {arenas: [HALL_ARENA, ...ARENA_LIST]}, '/arenas/league': ARENA_LEAGUE, '/conferences': CONFERENCES,
            '/teams/league': TEAM_LEAGUE, '/teams/mine': MY_TEAM, '/profile/leaderboard': LEADERS, '/arenas/42/chat': HALL_ARENA_CHAT,
            '/social/presence': PRESENCE} : {}),
        ...(opt.tournament ? {'/tournaments/7': TOURNAMENT} : {}),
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
// --click <data-testid>[,<data-testid>...]: clicks before the shot, in order (an open menu, a dialog and its steps).
for (const testId of opt.click.split(',').filter(Boolean)) {
    await page.getByTestId(testId).click();
    await page.waitForTimeout(300);
}
await page.waitForTimeout(Number(opt.wait));

mkdirSync(opt.out, {recursive: true});
await page.screenshot({path: `${opt.out}/page.png`, fullPage: opt.full});
const box = (selector) => page.locator(selector).first().boundingBox({timeout: 2000}).catch(() => null);
const report = {
    window: {width: Number(opt.width), height: Number(opt.height), scale: Number(opt.scale)},
    sideColumn: await box('[data-testid="side-column"]'),
    chatPanel: await box('[data-testid="game-chat-panel"]'),
    chatFeed: await box('[data-testid="game-chat-feed"]'),
};
writeFileSync(`${opt.out}/boxes.json`, JSON.stringify(report, null, 2));
console.log(JSON.stringify(report));
await browser.close();
