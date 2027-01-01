# Regence platform guide

What is on regence.club, where to find it, how to use it - and what the site deliberately does not do. For players,
coaches, moderators and anyone who helps with the project. Ukrainian version: [PLATFORM_GUIDE.uk.md](PLATFORM_GUIDE.uk.md).

State of the site: December 2026, version 0.x (beta). Addresses in `code` are the page paths on regence.club; menu
paths are written as **Group → Item**.

---

## 1. What Regence is

Regence is a chess club in the browser: live games with people, historical bots that play in the style of the great
masters, arenas and tournaments, puzzles, a school with a full course, and a community with clubs and coaches.

Principles that shape everything below:

- **Free.** There are no paid plans. The project lives on voluntary support (`/support`); the supporter's badge gives
  nothing in play.
- **Open to everyone.** Any registered player may enter any arena or tournament and challenge any other player. There
  are no rating or game-count thresholds - a beginner may meet the strongest player. The only barrier is a confirmed
  fair-play violation.
- **Fair play first.** During your own live game the site gives you no engine evaluations or moves.
- **Two languages.** English and Ukrainian, chosen in Settings. The first visit follows the browser: a browser set to
  Ukrainian opens the site in Ukrainian, any other language in English; the player's own choice is remembered.

---

## 2. Getting started

### Without an account (guest)

A guest can play the bots and the free board, solve rated puzzles, the daily puzzle and theme training, read the
school, watch games and browse the library. Nothing of a guest is saved: no rating, progress or history.

### Creating an account

Open **Log in** and choose the **Sign up** tab at the top (what you already typed stays). You choose a username and a password and accept the terms, community rules and privacy
summary. During the beta, sign-up may need an invite code.

- **Age.** Players aged 16 and older register themselves. A younger player is registered by a parent or guardian in
  **kid mode** (section 13), with a guardian code.
- **Sign-in with Google** works when it is enabled on the site; an account with the same confirmed e-mail is linked
  automatically, unless it is already linked to a different Google account - then that sign-in is refused. Changing or resetting the password, or changing or unlinking the e-mail, unlinks Google (yours too);
  signing in with Google again links it back when Google's address is the account's. If someone else changed your
  e-mail, put yours back: their Google is unlinked and cannot link again, while a password change alone would let it
  link again through their address.
- **Sign-in with Lichess** works when it is enabled on the site. The first time, you choose a name here and accept
  the terms like any registration; the account has no e-mail until you add one. Regence reads only who you are on
  Lichess and forgets Lichess's key at once. An existing account links Lichess in Settings → Sign-in with Lichess,
  after typing its password (on a child's account, the guardian code); an account made with Google sets a password first
  through "Forgot password".
  Unlinking is refused while it is your only way in (add an e-mail or Google first). Changing or resetting the password,
  or changing or unlinking the e-mail, unlinks Lichess too. Signing up with Lichess also turns on the daily import of
  your Lichess games (for the mentor's review and your own puzzles); turn it off on the import page. Linking Lichess to
  an existing account leaves your imports as they are.
- **E-mail is optional**, but without a confirmed e-mail a forgotten password cannot be recovered. When a new address
  replaces a confirmed one or is unlinked, the old address gets a letter saying so (no link; a new address is partly
  hidden).
- Two optional questions (how long you play, how strong you are) only set your starting point. Your starting rating
  is provisional for the first 30 games in each time control; until then it carries a "?" in the header, on the
  profile (yours and anyone's) beside each player's name in a game, on a lobby
  challenge, in the list of games being played now, in the leaderboard and in an arena's table.

### First steps

- New to chess: **School → Chess basics** (`/learn/basics`) - from the board to your first mate in a few minutes.
- Know the rules: **Play → New game** (`/`), or the **Daily workout** (`/workout`).
- Not sure of your level: **Trainers → Diagnostic exam** (`/exam`).

---

## 3. The screen

- **The header menu** has seven groups: **Play, Puzzles, School, Trainers, Watch, Community, Tools.** Each opens a list
  of pages. On a phone the menu opens as a panel.
- **The way back** (under the header, on the left): every page that is not itself in the menu shows "← <the page above
  it>" - an event goes back to the list of player tournaments, its table to the event, a lesson to its course.
- **Your game is on** (a green bar under the header): if you open another page during a live game, the bar names your
  opponent and its **Back to the board** button returns you to the game in one click. It goes away when the game ends.
- **Your avatar** (top right): Profile, Settings, Log out, Log out on all devices.
- **Notifications** (the bell): challenges, correspondence moves, club homework, moderation decisions.
- **Report a problem** sends a description and the technical trail of the page to the team.
- **The connection indicator** shows the delay to the server. During a game a badge over the board tells you when the
  connection is lost or restored. Moves and game answers made without a connection are sent when it is back; a seek,
  a challenge, an invitation, a rematch or a request to watch waits at most two minutes - after a longer break it is not sent, and the
  board says so. If the server fails to take a move (a short failure on its side), the board takes the move back with a
  note, and it is your turn again.

Board pages never need scrolling: the board always fits the window. On a laptop window (1280-1535 px wide) the side
columns are narrower, so the board takes the window's height; the side tabs then show the open tab's name and icons for
the others (the Chat tab keeps its name while it has unread messages). On a narrower window the panels stand under the
board and the board still takes the window's height.

---

## 4. Map of the site

The **Play** menu has three sections: **Play now** (a new game), **Tournaments** (with people first, then with bots) and
**Other modes**. The four tournament pages share a strip of tabs at the top, **With people** (arenas, tournaments by
players) and **With bots** (tournaments with bots, the time machine), so you move between them in one click.
The other long menus have headings too: **Puzzles** - Practice, Every day, Defense; **School** - Courses, Masters;
**Trainers** - Every day, Your level; **Community** - Rankings, Together. A menu's overview page stands last, below a
line: **All lessons**, **All trainers**, **Support the project**. **Watch** and **Tools** are short lists without headings.

| Menu | Page | Address | What you can do there |
|---|---|---|---|
| Play now | New game | `/` | Play a person (lobby, quick pairing, invitation link) or a bot; the free board |
| Tournaments, with people | Arenas | `/arenas` | Timed arenas and Swiss events against people; the monthly league |
| Tournaments, with people | Tournaments by players | `/events` | Tournaments any player organises: lists, the wizard, the organiser's tools (once the site turns them on) |
| Tournaments, with bots | Tournaments with bots | `/tournaments` | Round-robin and knockout tournaments against bots; the career ladder |
| Tournaments, with bots | Time machine | `/time-machine` | Play famous tournaments of the past with their full historical field; legends of the week and season |
| Other modes | Chess960 | `/play/960` | Fischer random chess against a bot or a person, on the main board |
| Other modes | Correspondence | `/correspondence` | Games with days per move (signed in) |
| Other modes | Simultaneous exhibitions | `/simuls` | Host or join a simul (signed in) |
| Other modes | Masters of the past | `/masters` | Play individual historical masters |
| Puzzles | Rated, daily, timed, themes, defence, save the game, own mistakes | `/puzzles` | Puzzle modes (section 6) |
| School | The big course | `/learn/course` | The full study programme, levels 0-5 |
| School | Chess basics, mating patterns, endgame trainer, master games explained | `/learn/...` | Lessons and exercises |
| School | Guess the master's move | `/guess` | Predict the master's move in a real game |
| School | Chess legends | `/champions` | The world champions and their games |
| Trainers | Daily workout, programmes, diagnostic exam | `/workout`, `/programs`, `/exam` | Your personal training plan |
| Trainers | Opening repertoire | `/repertoire` | Build and drill your openings |
| Trainers | Coaches' games, all trainers | `/train/games`, `/train` | Vision, memory and calculation trainers, mini-games |
| Trainers | Mating technique in the endgame | `/train/mating` | Won endings to mate and draws to hold, a new setup each time |
| Watch | Live games, game library | `/watch`, `/library` | Watch games in progress; the archive and the library |
| Community | Leaderboard, conferences, teams | `/leaderboard`, `/conferences`, `/teams` | Rankings and team competitions |
| Community | Clubs and coaches | `/clubs` | Coaching clubs with homework |
| Community | Feed, messages | `/feed`, `/messages` | Posts and private messages (not in kid mode) |
| Help | Help | `/help` | Answers to common questions (a forgotten password or guardian code, reports, kid mode, your data); linked from "About" |
| Help | Accessibility | `/accessibility` | The accessibility statement: what works (keyboard, screen readers, blindfold, contrast, not by colour alone, less motion), what does not yet, how to report a barrier; linked from "About" and "Help" |
| Community | Support the project | `/support` | Voluntary support and the supporter's badge |
| Tools | Analysis board | `/tools` | Analyse any position with the engine |
| Tools | Games from other sites | `/import` | Import your lichess and chess.com games |
| Tools | Shared analysis | `/study` | A room where several people analyse one board |

Other pages: your profile `/profile/<name>`, settings `/settings`, a finished game `/game/<id>` (a new game's link is a random short id; old numeric links still open), rules `/rules`,
privacy `/privacy`, terms `/terms`, moderation transparency `/transparency`, about and licences `/about`.

---

## 5. Playing

### 5.1 A game against a person

On **Play → New game** (`/`):

- **The New game window** opens straight from the menu and starts with four choices: **Quick game** (a player of your
  time control), **With a friend** (the invitation link or challenge), **A bot** and **Tournament now** (the current or
  nearest arena in one click). Your last choice is remembered, so next time the window opens at its start step.
- **Your activity.** Signed in, you see a two-line strip at the top of the left column: your games of the last three
  months and of today, one square for each day of the last two weeks (greener for more games), how many days in a row you
  have played and your best run of the year. The arrow on the right opens the whole quarter, one square per day; the
  strip or the quarter is remembered for your next visit. A day not yet played does not break the run; the day changes
  at 00:00 UTC. The calendar hides while a game is on and while your own challenge waits; the whole year is in your profile.
- **Lobby.** Open challenges of other players, filtered by time control (bullet, blitz, rapid, classical) and by
  rated or casual. Click a challenge to accept it. A signed-in player sees on each rated challenge what accepting
  would change their rating by: win / draw / loss, such as **+11/+1/-9**. Hold the pointer over the numbers to read them
  in words. The site works them out by the same rule it applies when the game ends.
- **Quick pairing.** Pick a time control; you are paired with a waiting player, or your challenge appears in the
  lobby. If nobody takes it within 30 seconds, the card of your challenge offers a bot instead (the challenge is then
  withdrawn).
- **Invitation by link.** Create a private challenge (time, colour, rated or casual, odds, Chess960) and send the link.
  **Cancel** next to the link withdraws it: nobody can accept it any more.
- **Your game has started** while you are in another tab or program: a louder sound, a system notification (if your
  browser allows notifications from the site) and a blinking tab title until you come back. Turn it off in Settings ->
  Sound.
- **Friends** (Community -> Friends, `/friends`): the players you follow, those online first, with the status dot, the
  avatar, the ratings, "friends" when you follow each other, your personal score against each as +wins -losses =draws (all
  finished games between you), a search by name and **Challenge** next to each.
- **Challenge a player** from their profile. A window asks the terms first - the time control, rated or casual, your
  colour - and **Send the challenge** sends it. The card of your challenge has **Cancel** until the player answers;
  a cancelled challenge also disappears from the player's notifications.
- **Odds:** material, time, or the "hourglass" clock (the time you spend goes to your opponent). A game with odds
  does not change ratings; its rematch keeps the same odds for the same player, who then plays the other colour.

You can play **one live game at a time**. Correspondence games and simuls are separate and do not count.

**During the game**

- Move by clicking or dragging. **Premoves** are allowed. The whole board works from the **keyboard**: Tab to the
  board, arrows to move between squares, Enter or Space to pick a square.
- **Not by colour alone:** right and wrong answers in lessons, quizzes and trainers carry a tick or a cross besides
  green and red, and the coach's arrows differ by line as well as colour - the best move solid, the opponent's threat
  dashed, the idea dotted.
- **Screen readers:** the board of a game and the boards of puzzles, lessons and trainers name every square with its
  piece and read every move out; the game viewer reads each move as you page through it; a marked answer says "right answer" or "wrong answer". What works and what
  does not yet is on the **Accessibility** page (`/accessibility`, linked from About and Help).
- **← → ↑ ↓ / Home / End** page through the moves of the game.
- **Offer a draw, resign, abort** (abort only before the second half-move, never in an arena game).
- **Against a bot**: **Abort game** until your first move in any bot game - casual, ladder or tournament - it is not
  saved and does not count (a tournament game can be played later). A new ladder game started before your first move
  cancels the old one the same way - also when you play Black and only the bot has moved; started after it, it counts
  the unfinished game as a loss. **Abort game** cancels only the game of its own tab: if you have started another ladder
  game since, in another tab, the old tab says the game can no longer be aborted, and the new game goes on. The clock starts with your first move, so a game you have not begun is never lost on
  time. **Pause** only in a casual game. A game cut short by a reload, a closed page
  or a power cut continues when you come back: on your move your clock has kept running, as in a live game; on the
  bot's move neither clock pays for the break - the bot thinks its move again.
- **Play the other side** in a casual game against a bot: after you confirm, the game so far ends without a result (it
  is not saved), and a new game against the same bot goes on from the same position with the other colour, the same
  handicap and full clocks of the same time control. The board turns; if it is now the bot's move, it moves at once (a
  pause ends with the old game). Moves before the switch do not count towards a repetition. Not in a ladder or
  tournament game, whose result counts.
- **Chat** with your opponent (up to 140 characters), or quick phrases that each player sees in their own language. The
  conversation stays when the page reloads or the connection drops. On a wide screen the Chat tab fills the whole side
  column, and a new message scrolls into view unless you are reading older ones; under the input there is a row of emoji
  for your message and a named Send button.
- **The clock** runs only for the side to move and is kept by the server, so a slow connection never costs you time:
  up to 0.3 s per move and 2 s per game of network delay is given back.
- **Leaving.** If you do not make your first move within 30 seconds, the game is aborted. If you disconnect - or leave
  the board for another page or close its tab, even with other tabs of the site open - for 3 minutes in bullet and blitz
  (5 in rapid, 10 in classical), you lose the game; leaving the board also takes your lobby challenge down. A lost connection does not stop your clock. A move, a resignation, an abort, a claim or a draw offer or answer you make while the connection is silently dead is not lost: it goes out again as soon as the connection is back - a draw offer or answer only if the position is still the same, otherwise the board shows the game as it is now. When your opponent disconnects, the board
  says so; after 30 seconds in bullet and blitz (60 seconds in rapid and classical) you may claim the win or call it a
  draw at once, or keep waiting for the automatic win. If they come back first, the game goes on.

**After the game:** rematch, the game summary (accuracy, mistakes, evaluation graph), the full review, and up to
three "club coach" cards: a puzzle from your costliest mistake, the place you left your repertoire, a lesson on the
theme of your mistake. **New game** is open right away: a search or a link for a friend started from it leaves the
finished game and withdraws a rematch offer still pending.

### 5.2 Ratings

There are separate ratings for **bullet, blitz, rapid and classical**. The category is set by the estimated game
length "base + 40 × increment" (boundaries at 3, 8 and 25 minutes). Elo: K = 40 for your first 30 games in a
category, then 20, and 10 from 2400. Casual games, games with odds, correspondence and casual games against a bot do
not change these ratings (the bot ladder and puzzles have their own ratings). A tournament game against a bot and an
arena game against a house bot do change them, like any rated game.

Equal places are decided the same way every time, in each table:
- the rating leaderboard: more games in the category, then the earlier account;
- arena places: performance in the arena, then fewer games, then the earlier joiner; a custom Swiss first applies the
  tie-breaks its organiser chose;
- a bot tournament: in a round robin the games between the tied players, then Sonneborn–Berger, then the starting number;
  in a Swiss, Buchholz, then Sonneborn–Berger, then the starting number;
- the season league: the best single arena, then fewer arenas, then the name;
- the timed puzzle tables: equal results share a place.

The tournament and arena pages name this order in a line under their table.

### 5.3 Bots

Historical bots play in the style of their prototypes (an opening book from their games, a style of choosing moves)
at a measured strength. Where: **Play → New game** (choose a bot), **Masters of the past**, **Tournaments**, **Time
machine**. You can also build your own opponent from sliders (style and strength) in the workshop. Against a bot you
may play with the mentor (each of your moves is checked) - such a game does not count for the bot ladder.

A bot spends its clock the way people of its strength do in the time control you chose (measured on millions of games
from the open Lichess database): quick in the opening, longer in the middlegame, fast when short of time, and it uses
its increment the way people do instead of piling it up. A forced reply comes at once, a known opening line quickly. A
weak bot can sometimes lose on time; the stronger the bot, the rarer that is: a strong bot keeps time in hand for the
moves to come. A bot that gives time odds plays its shorter clock as a whole game; with the "hourglass" odds it answers
after a short pause, as before.

### 5.4 Chess960

Chess960 is played on the main board, like any other game: the same clocks, sounds, move list, premoves and
navigation. **Play → Chess960** (`/play/960`) opens the New game window at the historical bots with the variant
"Fischer random (960)" chosen; the same choice is in the bot panel for any bot, with an optional setup number
(0-959, empty - a random one), and in an invitation by link for a game with a person. Castling: click the king, then
the rook it castles with (dots show both squares). Games against a bot are unrated and are saved to your history like
any bot game; a game with a person is rated like an ordinary one.

---

## 6. Puzzles

Every puzzle, lesson, trainer and test with a board is played on the same big board as a game: the section and the
task on the left, the board in the middle, the answers and buttons on the right between the player bars.

**Puzzles** (`/puzzles`) has these modes:

- **Rated** - your puzzle rating rises and falls with each puzzle.
- **Daily** - one puzzle a day for everyone.
- **Timed** - as many as you can in 3 or 5 minutes; a weekly leaderboard (signed in).
- **Themes** - 127 tactical themes in 12 sections.
- **Defence** - find the only move that saves the position (signed in).
- **Save the game** - hold a worse position.
- **Own mistakes** - puzzles made from your own games, repeated after 1, 3, 7 and 21 days (signed in).

Before the first puzzle every mode is a card with a position it serves, seen from the side that solves it: today's daily
puzzle, an example of the first technique, an example of saving a game, a fresh exercise, a defence drill at your stage
and your next mistake. Rated and Timed show their sign: their puzzle is picked only when you begin. Each card says what it
does: Start or Open.

**Puzzle books** (`/puzzles/books`, signed in): over 1,500 puzzles of a full chess course in 13 books by theme - mate
in one, attack and defence, pawn promotion, double attack, mate threats, opening traps, mate in two, tactical methods,
stalemate to the rescue, how a master played, the endgame, masters' combinations and masterpieces. A book is solved in
order from its first unsolved puzzle, with Previous and Skip; each book's card shows how many you have solved. Book
puzzles do not change your puzzle rating; they also appear in the themes they belong to.

The solution is checked on the server move by move; a wrong move ends the attempt.

---

## 7. School and trainers

- **The big course** (`/learn/course`): one programme from the rules to master level, levels 0-5 by branch. Steps
  lead into the right section and are credited automatically when you complete them; level exams confirm a level.
  Every module is a card with the position of its first exercise (a click on it opens that exercise) and a button that
  leads to the first step you have not done yet: **Start**, **Continue**, or **Go through again** for a module you have
  passed.
- **Chess basics, mating patterns, endgame trainer, master games explained** - lessons with questions on the board.
  The endgame trainer (`/learn/endgames`) shows every exercise as a card with its position, from the side you will play,
  its task and a **Start** button, in three parts: the must-know positions by stage, more exercises by goal, and the
  studies to win and to draw. A solved one is marked **Completed** and offers **Go through again**. The minimum every
  player needs - simple mates, the rule of the square, key squares and opposition, the Lucena and Philidor positions -
  is marked **Essential**, and each stage goes from mates to pawn endings, then rook endings, then the rest. Signed in,
  every position you play comes back for review: the next day, after a week, after a month, then every three months;
  a missed one comes back the next day. The positions due now are on top of the trainer under **Review**, and after an
  attempt the exercise says when it comes back. A solved pawn, rook or unequal ending offers its other side: after a
  win, a position of the same material where you hold the draw with the weaker side, and after a held draw, the win.
  Among the exercises
  are the classic positions every player meets: triangulation, queen against a pawn on the seventh, the rook-ending
  defences (on the last rank, on the short side, from the front), the rule of five, the Centurini position and the other
  endings of bishops of one colour, queen against rook, rook and bishop against rook, and bishop and knight against
  rook. In some defences the attacker starts: the computer makes the first move, then you hold the draw.
  The mating patterns course (`/learn/mates`) shows each of its twenty patterns as a card with the mate it is named for
  (from its first demonstration, seen from the side that mates), a one-line description and the number of puzzles, with
  a bar of the completed patterns; the final test has its own part below.
  The School page (`/learn`) lists its lessons by course: each course shows a bar of the lessons you completed, and each
  lesson is a card with its first position, a one-line summary, your exam result and a **Start**, **Continue** or
  **Go through again** button.
  The tactics course also teaches when a tactic fails: in **The false fork** and **The false pin** you check a fork
  or a pin before you trust it, and answer why one does not work.
  The strategy course explains when **The bishop pair** is stronger than a bishop and a knight, and in **Blockade: a
  knight, not the queen** why a knight stops a passed pawn better than the queen does.
  The master games collection (`/learn/classics`) groups its games by century. Each game is a card with the position of
  its first "what would you play?" stop, seen from the side to move, the players, the event, year and result, and the
  number of stops.
  Once every section of the chess basics is completed, the basics page offers **Get your certificate**: a certificate
  with your nick, the sections and the day you completed the last one, to save as a picture or print.
- **Chess terms** (`/learn/glossary`) - fork, pin, opposition, zugzwang and about forty other words of chess, each
  explained in a few lines, in four parts: rules, tactics, strategy and endgame, alphabetically. Each term names the
  lessons that teach it. Under the steps of a lesson, **Terms of this lesson** opens a term's explanation right there.
- **Guess the master's move** - play through a master game and predict the moves.
- **Daily workout** (`/workout`) - a short plan for today and "My week" with your results.
- **Training programmes** (`/programs`) and the **diagnostic exam** (`/exam`); a test's positions are played on the big
  board of a game, with the test on the left and the task and "I don't know" on the right.
- **All trainers** (`/train`) - board vision, memory, calculation, "plan in this position", "recognise the
  structure", mini-games; some can be played with a friend by link (up to five open rooms at a time: a sixth closes
  your oldest; the same holds for joint review rooms you host). The drills stand in groups: how pieces move and
  strike, coordinates, memory and blindfold play, calculation, evaluation and plans. Each drill is a card with a
  position of its kind, new on every visit, and your record.
- **Mating technique in the endgame** (`/train/mating`) - two dozen endings to mate against the computer: king and
  pawn, queen, rook, two rooks, two bishops, bishop and knight against a king; the queen against a rook, minor pieces
  and a pawn; rook and bishop against rook; exotic wins longer than 50 moves (two knights against a pawn, two bishops
  against a knight). The "Hold the draw" section turns it round: you are the weaker side (knight or bishop against a
  rook, a lone king against a pawn...). The list shows each ending as a card with one of its setups, from the side you
  play, and its task; the card opens that very setup. Opening an ending again and **New setup** deal another position
  of the same pieces, checked by the endgame tables. Pick the computer's level - novice, club player, strong or perfect; the 50-move rule
  is counted on screen but does not stop the game. Play as fast as you like: if very many moves come in a short time,
  the computer answers a few seconds later and says so, and your move stays on the board. The endgame trainer of the School has the same level choice
  (perfect until you pick another).

---

## 8. Openings, library and watching

- **Opening repertoire** (`/repertoire`): your lines as a tree, drilled by spaced repetition; play against your
  repertoire; after a game the site shows where you left it.
- **Opening explorer** (in the analysis board): moves from a position with statistics and master games. Opening names
  (the explorer, a bot's favourite openings, the library, the masters' catalogue) show in the site's language: English is
  the original of the open openings table, Ukrainian a full translation of all its 3,865 names.
- **Live games** (`/watch`): watch games in progress, the game of the day, themed collections. Games of players
  against bots are shown there too, as a live diagram refreshed after each bot move (the lobby's "Live" tab links to
  them). Ladder and tournament games against bots are not shown (fair play). A child's game is shown only to the
  players the child follows, as with games between people.
- **Game library** (`/library`): collections of master games, filters by pawn structure and tactical theme.
- **Chess legends** (`/champions`): 38 players and their games, in the order of the history of the title. The cards cover
  the 19 world champions from Steinitz to Sindarov, the FIDE world champions of the split title (Ponomariov,
  Kasimdzhanov, Topalov), the challengers who played for the title (from Marshall to Caruana, Ivanchuk among them), and
  four great players who never did (Rubinstein, Keres, Geller, Korchnoi). Each card says which kind its player is and
  gives the years.
- **Import** (`/import`): your games from lichess and chess.com by nickname or pasted PGN; an optional daily import.
  Imported games are reviewed and give you personal puzzles.

---

## 9. Events

- **Arenas** (`/arenas`): play game after game during a set time. A win is 2 points, a draw 1; two wins in a row
  double your points. An agreed draw before move 10 brings no points to either side; until then a note under "Draw"
  (and in an incoming draw offer) says so. A decisive game shorter than 10 half-moves counts the first time two players
  have one; a second one between them brings no points to either side (a short game the opponent left or lost for fair
  play always counts). **Berserk** before your first move: half the time, no increment, an extra point for a win.
  Swiss arenas are played in rounds; a player still in another game when a round starts loses that round, and the
  opponent scores as for a bye. A Swiss division holds 256 players and takes up to 16 more before another opens; a
  division opened before the start takes the latest entrants of the full one with it, so nobody starts alone without a
  game. The top three get trophies in their profile. A finished arena shows the podium
  with the top three's numbers, the tournament summary (players, average rating, games, moves, white and black wins,
  draws, berserks) and, in the table, each player's points game by game. Every conference runs a bullet arena and a
  blitz arena every hour, each time another control (1+0, 1+1, 2+1; 3+0, 3+2, 5+0, 5+3), and every two hours a rapid
  10+0 arena or a Swiss (3+2, 5+3, 10+5, 15+10); the popular controls come more often. If nobody is
  free to play you for a few seconds, one of the arena's house bots (marked 🤖, measured from about 750 to 2000) takes the
  game - one of about your strength, and the bots near your rating take turns, so the same bot does not come every time: your rating counts as usual, the bot's never changes, and bots take no trophies or league places - in the
  arena table a bot's row has no number, and the places count people only. A house bot spends its clock the way people
  of its strength do, so a weak one sometimes loses on time and a strong one very rarely. If a side does
  not make its first move, the other side wins by no-show: the game shows so on the end screen, in the game history of
  the profile (without moves to view) and in the profile's totals. **Leave the arena** works at any time before the end:
  before the start your entry is simply gone; after it your games stay in the table, no new game comes, and **Come back**
  returns you while entry is open (a conference match board cannot be left). Joining is asking to play: the page starts
  looking for your opponent at once (in an arena not started yet - at its start, while the page is open), with no second
  press of **Play**; opening an arena you joined earlier waits for **Play**. The table comes first on the arena page,
  your row is marked and your place is named above it. After an arena game the board takes you back to the table by itself
  in five seconds (the big **Back to the tournament** button under the result counts them down and goes at once), opens it
  at your row and starts looking for your next opponent - there is no rematch or "to the lobby" in an arena game.
  **Pause** under that button takes you to the table without looking for an opponent: you play on when you press **Play**.
  While the arena page looks for your opponent, a banner above the table says **Pairing — be ready!**: the game opens by
  itself as soon as an opponent is found; its **Pause** stops the search, and the page says you are paused until **Play**.
  During an arena game and after it the column beside the board shows the tournament instead of the hall: its name and
  time, your place, your score against this opponent in the tournament, the table around you (the leaders, your
  neighbours and your opponent's row) and, in a second tab, the tournament chat; each player's place stands under their
  name as "#N". You may
  play another game while you are in an arena: the New game window and the pages of tournaments with bots then remind you
  that a game there pauses the arena (no new opponent comes until you are back) and offer the way back. Under the table (beside it on a wide screen, where it stays in view while the table scrolls) is the **tournament chat**: the participants write (a player the organiser
  removed only reads), anyone signed in reads, and a line can be reported with its flag (it is off in kid mode). Under the
  chat of a running arena are its **top boards**: the leaders' games in progress, live, with both clocks; a click on a
  board opens the game on the main board to watch. A click on a name in the table opens that player's **games in this
  tournament**: each opponent with their rating, the colour, the result (a link to the game) and the points won, a
  berserk game marked.
- **Tournaments by players** (`/events`; the menu item and the card on `/tournaments` appear once the site turns the
  feature on): any signed-in player may organise an arena (20-180 minutes) or a Swiss (3-15 rounds) with the wizard at
  `/events/new` - presets first, then the format, who may play, the time control, the start and the rules, and a
  summary before it is announced. How much you may organise grows with your games: up to 19 games - one tournament
  ahead and 16 players; 20-199 - three and 64; 200 and more - five and the format's cap (arena 500, Swiss 256); at most
  10 new tournaments a day. A club's coach organising for the club gets the second level at once. **Who may play** is
  your choice of membership, never strength: open to all, your club, your league team, invited players (a player with a
  block between you, either way, is not invited and is not told), or whoever has the entry code. The games are ordinary rated games; a custom tournament counts for neither the season league nor
  the Conference Cup.
  - *A Swiss* may ask players to **confirm presence** up to an hour before the start (round one pairs only those who
    did), let players in late until a round you choose, and pause up to 30 minutes between rounds. A player may sit
    out up to two rounds for half a point each, may leave at any time (results stay) and come back while entry is
    open. Two no-shows in a row withdraw a player automatically; the log says so, and entering again brings them back.
    Equal points are split by the **tie-breaks** the organiser orders in the wizard - Buchholz cut 1, Buchholz,
    Sonneborn-Berger, wins, direct encounter; the table shows a column for each. Points in the table are arena points
    (a win is 2), tie-breaks count game points (a win is 1).
  - *The organiser* can cancel before the start, remove a player with a reason (no-show, behaviour, at the player's
    request, another), and in a Swiss keep up to 10 pairs of players apart (siblings, one coach's students). If one of
    two players blocked the other, the site keeps them apart too. Such a pair still meets only if every other pairing is
    impossible.
  - *The organiser's log* on the tournament page lists every action - announced, cancelled, a player removed and why,
    a pair kept apart or allowed again (without names), a player withdrawn after no-shows. The organiser, every
    participant and a removed player see it.
  - A child in kid mode organises from presets only, with no free text, and their name as organiser is masked like
    any hidden child's.
- **Conferences** (`/conferences`): the country you choose on that page puts you in one of five conferences with its own arena
  schedule. The ten best of a conference score for it; the Conference Cup is the monthly sum over the site's arenas, Swisses and conference matches (a custom tournament does not
  count, as it does not count for the season league); on Saturdays two
  conferences play a match. A player marked for unfair play, or an account closed for deletion, adds nothing to a
  conference - in an arena, the Cup or a match - and has no place in any table: arena places, the season league,
  puzzle tables, the rating leaderboard. Your conference can be changed once a season. A conference shows in the Cup and its matches
  once 8 players have chosen one of its countries; until then the page tells you how many your conference has.
- **Monthly league** (on `/arenas`): arena points of the month per time control.
- **Tournaments against bots** (`/tournaments`): round-robin and knockout, and a career of tournaments of rising
  strength. A game you started and left is resumed in the same browser; elsewhere, starting it again counts it as a loss,
  and the site asks you first. If the server cannot save a finished game, the board says so instead of staying silent;
  a game that could not be sent for lack of connection is kept in the browser and sent when you next open the board.
  You may run as many tournaments as you like; the server plays the bots' games of everyone's tournaments in turn, so
  many tournaments at once advance a little slower. If you withdraw, your remaining games are losses and the bots' games
  of that tournament are not played any more.
- **Time machine** (`/time-machine`): 50 famous tournaments of the past with their real fields; **legends of the
  week** (one event a week for everyone) and the monthly **legends season**.
- **Correspondence** (`/correspondence`): a game is played on the main board, with its moves, sounds and keyboard as
  in a live game (no clock, no coach or x-ray: it is a game against a person). Days per move, up to several games at once, challenge anyone by name or
  open a challenge for all. Casual (no rating). A day before your deadline (12 hours in one-day games) the bell and,
  if turned on, a system notification remind you that it is your move. Going away? Take a **vacation** on the
  correspondence page: up to 14 days a year; while it lasts your move deadlines do not run (it cannot be cut short).
  Book it before a deadline passes: a game whose deadline has already passed is lost on time, and a vacation or a late
  move does not bring it back.
- **Simuls** (`/simuls`): a host plays 2-30 boards at once; boards are played like correspondence games. Your board
  is the main board, and every other board of the simul is shown live beside it - click one to go to it; the host
  also gets "Next board where it is your move". The host can end a running simul at any time ("End the simul"):
  every board still being played ends in a draw.

---

## 10. Community

- **Profile** (`/profile/<name>`): a header with a cover, a big avatar with the status dot, the club title, the line of
  totals and a card per rating with its change over the latest 20 games; below - games, achievements, the activity
  calendar. Marks after a
  name: a cup for a podium place in the last 24 hours, a wreath for a supporter.
- **Avatar** (Settings -> Avatar): a "Pieces" tab - any piece of the site's illustrated piece sets - and a "People"
  tab - illustrated portraits in five drawing styles (24 each); then one of eight background colours. Until you choose,
  the avatar is a piece picked from your name. All pictures come from the site itself.
- **Status dot** next to a player (profile, leaderboard, player search, arena standings, the lobby, the game chat, the
  Watch page, a club's members, the boards of a conference match): green - online, yellow -
  playing, so busy for a challenge (a click opens the game to watch), a hollow grey ring - offline; in the arena
  standings and on a profile its word (online, playing, offline) stands beside it on one line. Only signed-in players see the dots. Settings ->
  Avatar -> "Show my online status" hides yours from everyone else. It hides the dot only: a game you are playing is
  still listed among the live games and in tournament tables.
- **Follow, challenge, block** from a profile: "Block" asks first, "Unblock" in the same place undoes it (also in a
  conversation's header). A block in either direction closes challenges, simuls and clubs between you, and the host's joint review room to
  the other player; two players in one room with a block between them do not see each other's chat lines. If you blocked
  the player yourself, the refusal says so (unblock them first); the player you blocked is not told about the block.
  A club you have already joined still brings its coach's homework after you block the coach; leave the club to
  stop it.
  The same "Block" (a crossed circle, with the same question) sits next to the opponent's messages in the game chat and
  next to someone else's post or comment; blocking from the game chat closes that chat for both of you at once.
- **Messages** (`/messages`) and **Feed** (`/feed`): private messages and posts with game, puzzle and lesson cards.
  A day holds at most 300 messages, 200 comments and 50 posts per player - far more than a conversation needs, it only
  stops a flood.
- **Teams** (`/teams`): a monthly league; points for games between players of different teams.
- **Clubs and coaches** (`/clubs`): a coach leads up to 5 clubs of up to 60 students, gives homework from the course
  and trainers (up to 10 a day per club; a deleted homework still counts for that day) and sees each student's
  progress. Students join with the invite link; a coach may list the club in the
  public catalogue. Free for everyone. **A table for the club's own website:** the coach makes a secret key on the club
  page, and the club's site shows the students' names, ratings and the games, wins, draws and losses of the last 30
  days; children appear only after their guardian allows it by an e-mailed link.
- **Shared analysis** (`/study`): a room where the host moves the board and everyone sees it.
- **Leaderboard** (`/leaderboard`): rankings by time control.
- **Reports and moderation.** Report a player or anything a player wrote for others - a message, a post, a comment,
  a study room chat line, a club's name and description, a homework, a team name (the flag next to it); moderators decide, and every penalising decision
  comes with its reasons and a link to object within 180 days - another moderator reviews the objection. A
  communication ban stops every text you write for others (chats, messages, posts, names and descriptions), and each
  refusal says when it ends. Public statistics of moderation: `/transparency`.

---

## 11. Tools

- **Analysis board** (`/tools`): set up any position (FEN, editor), engine lines, the opening explorer, "find the
  mate". Not available for the position of your own live game.
- **Game review** of any finished game from its page (`/game/<id>`): accuracy, mistakes, moves explained in words,
  "I disagree" with an evaluation. The game is shown on the big board of a game, with the evaluation bar beside it, the
  review on the left and the moves on the right.
- **Games from other sites** (`/import`) and **Shared analysis** (`/study`) - see above.

---

## 12. Settings and your data

**Settings** (`/settings`):

- **Appearance:** the site's colours - "Classic wood" (the default), "Calm charcoal", "Forest", "Slate", "Midnight", "High contrast", and seven style skins that also change the headings' typeface and the corners - "Art Deco", "Bauhaus", "Nordic", "Ink and vermilion", "Illuminated manuscript", "Terminal", "Royal velvet" (every text reaches at least WCAG AA on every surface, "High contrast" AAA); board colours and textures, piece sets, theme bundles, backgrounds, sounds; move list in letters or
  figurines.
- **Language:** English or Ukrainian.
- **Notifications on this device** (system notifications) for correspondence moves, simuls, clubs and comments.
- **Sign-in methods:** password, Google, Lichess (link or unlink); log out on all devices.
- **Two-step sign-in:** after the password, sign-in also asks for a code from an authenticator app on your phone; you
  get 8 one-time recovery codes for a lost phone. Turning it on (and off) asks for your password; an account made with
  Google sets a password first (Sign in → Forgot password). Required for moderators: after you turn it on, the site owner
  confirms the appointment, and if you turn it off and on again the owner confirms it once more (the moderation page
  says when it waits for that).
- **Signed-in devices:** every browser where your account is signed in (browser and system, dates, "this device");
  sign out any one of them. A copied sign-in is closed automatically. At most 30 devices stay signed in: a new sign-in
  past that signs out the one used least recently.
- **My data:** download everything the site holds about you (up to three times an hour; blocks - only the ones you
  made); delete your account. A live, correspondence or simul game
  still running is finished or resigned first, so no opponent is left with a game that can never move again.

**Deleting an account** closes it at once; logging in within 10 days restores it. After that, personal data,
messages and posts are erased; your games stay in your opponents' history, where you are shown as "Deleted player", with no profile.
The deletion is confirmed with the password; a child's account may use the guardian code instead (a child's account made
with Google has no password, so once the guardian closes it, it cannot be restored). An adult account made with Google
sets a password first (Sign in → Forgot password).

**On a phone:** open the site and choose "Add to home screen" / "Install" - it works like an app.

---

## 13. Kid mode

A player under 16 is registered by a parent or guardian in kid mode. In kid mode free-text chat, private messages
and the feed are off (quick chat phrases remain), and personal invitations to or from the child need the child to
follow the other player first. A child can still block a player, and unblock them, from that player's profile. The child's online status dot is shown only to the players the child follows, and only
they may watch the child's live games or see them in the list of games in progress. To everyone else the child's
profile does not exist: the profile, its games and history are not found, the child is not on the leaderboard, an
earlier conversation with the child leaves their message list, and in
the games of others, in the game cards of messages and posts, and in the tables of arenas, leagues, legends weeks,
timed puzzles, teams, the lobby, a joint review room and a club's student list (the coach sees the name) the child appears as "Hidden player" in their own place; a
stranger cannot attach the child's game in progress. In a joint review room the child sees no chat and reads the host's
question text only from a host the child follows - from anyone else the question shows as "Choose an answer" with
numbered options, and the child can still answer it. A room holds at most 100 players at once. Only the guardian code turns kid mode off. A child cannot open a
club or create a team (their names and texts are read by everyone), but can join them: the clubs and teams pages show
a short note in place of those forms. If a coach's account is put into kid mode, the club leaves the catalogue, the
coach's club page shows a note in place of the homework form and of the name, description and listing fields
(replacing the invite code, removing a student and disbanding the club stay), players the child does not follow see the coach as "Hidden player", no
description and homework without its title and note (the exercises stay), and the invite link, like a guardian's
consent, lets in only the players the child follows. A child joins only the club of a coach the
site has checked, and only after the guardian opens the link in a letter to the account's confirmed address and presses
"I agree"; until then the coach does not see
the child. If kid mode is turned on for an account that is already in clubs, the child leaves every club at once, whoever
the coach, until the guardian agrees again by the link in a letter for each club; with a new guardian code the letters
come once the guardian links their own address. Nothing is lost: the guardian's consent brings the child back. The clubs
page lists such clubs under "Waiting for the guardian's consent". From there a child sends the guardian the letter again
(also for a club whose coach the site has not checked), and a player whose kid mode is off comes back with one button.
Either can withdraw the request. On a child's account that address is the guardian's: only the guardian code links, changes or removes it
(Settings → E-mail), and signing a child up with Google does not take the child's Google address. Setting a guardian
code on an existing account unlinks the address linked before it (the child may have linked their own); the guardian
then links theirs with the code. A forgotten guardian
code: Settings → Kid mode → "Forgot the guardian code?" sends a letter with a link (valid for an hour) to the guardian's
address linked with the code. Without a linked address no letter is sent (the child could otherwise type their own):
the guardian should link their e-mail right after setting the code, and a code lost without one is reset by the site's
support. The link sets a new code; kid mode stays on.

---

## 14. Fair play

- During your live game against a person you get no engine evaluations, hints or bot moves from the site.
- In a correspondence game or on a simul board the engine does not look at the game's current position while it is
  played (analysis, hints, bots from that position); any other position stays open, and so do the starting position
  and the ordinary openings, which any opening book shows. An import of a game that passes that position, and the
  review of such an imported game, wait until the correspondence game moves on.
- Using outside help (an engine, another person) in a game against a person is forbidden.
- The site watches move timing after each game; automation only asks a moderator to look - a moderator decides, with
  a written reason and a right of appeal. If a past opponent is found cheating, the rating you lost to them is given
  back: a notification says how much, and the rating chart shows the point.
- A player marked for unfair play still plays in the lobby, but without rating: their challenge in the lobby and their
  link show "casual", and a game with them never changes anyone's rating. Their games in tournaments against bots are unrated too.
  A rated challenge they had open in the lobby when they were marked is withdrawn, and their search ends; a new
  challenge they publish is casual.
- Bot games, puzzles and training have their own rules: a hint or a takeback makes a ladder game not count, while in a
  tournament game the same help (an engine hint, the mentor, analysis, a takeback) is a loss - rated, like every
  tournament game. Help is anything that asks the engine or the opening statistics while such a game is open, in any
  tab: analysis, the opening explorer, the Fischer-chess bot, playing against your repertoire, importing or reviewing a
  game, a draw offer to a bot after move 10.

---

## 15. What Regence does not do

| You might look for | Regence | Instead |
|---|---|---|
| A paid premium plan | No paid plans; everything is free | Support the project voluntarily (`/support`) |
| Engine help during a live game | Never, by design | Review the game after it ends |
| Takebacks in a game against a person | Not available | Casual games and bots for practice |
| Tournaments only for your rating | No strength-gated events | Arena pairing prefers close scores and ratings |
| Several live games at once | One live game at a time | Correspondence and simuls run alongside |
| Variants other than Chess960 and odds | Not available | Chess960 (`/play/960`), odds in invitations |
| A native phone app | Not in stores | Install the site to the home screen |
| A course builder for coaches | Not yet (planned, frozen until the platform is stable) | Clubs with homework from the course and trainers |
| Recovering a password without e-mail | Not possible | Confirm an e-mail in Settings |
| Free-text chat for children | Off in kid mode | Quick phrases |
| Rated correspondence games | Correspondence is casual | Live rated games |
| Ratings linked to FIDE or another site | Regence ratings are its own | Import your games to train on them |

---

## 16. Help and rules

- **Report a problem** - from the menu, on any page.
- **Rules** (`/rules`), **Terms of use** (`/terms`), **Privacy** (`/privacy`), **Moderation transparency**
  (`/transparency`), **About and licences** (`/about`).
- **Who runs regence** - the terms, the privacy summary and the help page end with it: a non-commercial personal project
  of a private individual in Ukraine; questions, complaints, privacy requests and notices go to `support@regence.club`.
- **Open data** - the transparency page lists the read-only open API and links to its OpenAPI 3 description
  (`/api/v1/public/openapi.json`), which code generators and API tools read as is.
