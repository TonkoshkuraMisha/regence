# Research notes

The studies behind the sections of the site, in one document (02-03.12.2026; each was a file of its own under
`docs/research/`, `docs/training/` or `docs/`). They record why a section works the way it does; the code and
`ARCHITECTURE.md` say how it works today.

## Contents

- [Arenas between players: fair rules, schedule, time controls, groups](#arenas-between-players-fair-rules-schedule-time-controls-groups)
- [The Big Course: a single study program (design, 15.11.2026)](#the-big-course-a-single-study-program-design-15112026)
- [Review of the owner's study library (15.11.2026)](#review-of-the-owners-study-library-15112026)
- [Library game annotations - design (task 27.4)](#library-game-annotations---design-task-274)
- [Catalog of tactical techniques and exercise themes](#catalog-of-tactical-techniques-and-exercise-themes)
- [Strength profile of the historical bots by game phase](#strength-profile-of-the-historical-bots-by-game-phase)
- [Analysis of a reference chess training program (2007)](#analysis-of-a-reference-chess-training-program-2007)
- [Navigation benchmark: where things live on other chess sites and on ours](#navigation-benchmark-where-things-live-on-other-chess-sites-and-on-ours)
- [Chess data: how games, positions and players are stored (task 29.2)](#chess-data-how-games-positions-and-players-are-stored-task-292)
- [Database audit (task 29.1), 2026-11-17](#database-audit-task-291-2026-11-17)

---

<!-- Was docs/research/arenas.md until 03.12.2026 -->
## Arenas between players: fair rules, schedule, time controls, groups

A proposal for the owner (17.11). **Owner decisions (17.11): everything as recommended** - "last start" and results after the
last game; groups by strength (open + rating groups + divisions), not by geography; rules: no-show = loss,
early draw gives no points, berserk, lag quota; a compact schedule at launch. The foundation already exists (task 17.2): scheduled arenas, waiting and pairs in Redis, points
2/1/0, "fire" after two wins in a row, Swiss rapid 10+5. Below is what to take from other platforms, which of their shortcomings
to remove and how to arrange it for us. The numbers are starting settings: they are all in one place in the code and can be changed without migrations.

### 0. State as of 17.11.2026

This proposal was accepted by the owner and implemented in sprint 33; below it is kept as a record of the idea and the decisions.
The rules in force are written in the code - at the top of the modules named in the table.

| Plan step | Task | Where in the code | Pull request |
|---|---|---|---|
| Fair ending: last start, results after the last game, no-show, early draw | 33.1 | `src/services/arena.py` | #158 |
| Divisions on overflow (the games-played admission requirement and rating groups were cancelled - see below) | 33.2 | `src/services/arena.py` (`check_entry`, `join`) | #159 |
| Berserk and lag quota | 33.3 | `arena.py` (`berserk`), `src/services/game_state.py` (`lag_credit_ms`) | #160 |
| Schedule by conference, reminders, lobby announcement | 33.4 | `src/services/arena_schedule.py`, `arena.py` (`send_reminders`) | #161 |
| Conferences: country, arena standings, Cup of the month | 33.6 | `src/services/conferences.py` | #162 |
| Arena awards | 33.5 | not done | — |

Differences from the text below, approved by the owner on 17.11: Swiss events belong to each conference; "no more than two
arenas at the same time" within one conference held until 27.12.2026, when the owner asked for many time controls and
formats every hour or two (task 48.39, §6); the home zone of the Eastern conference is Delhi; berserk gives no bonus for a win by no-show, and on "fire" the bonus
is added after doubling. Conference matches ("later" in §9) are not done.

**Owner decision of 17.11.2026 - no division of players by strength whatsoever.** The "10 rated games" threshold and arenas with a
rating ceiling (up to 1300 / 1700 / 2100) from §5 were cancelled and removed from the code: any registered player
may enter any arena, and the only condition is fair play. Everything said in §5-§6 below about rating groups and
admission by number of games remains as a history of the discussion and is no longer in force.

### 1. How others do it and what is wrong with that

| Platform | End of the arena | Problem |
|---|---|---|
| chess.com (Arena) | by timer; games in progress are aborted / not counted | the player loses a game already half played; the last minutes are a lottery |
| lichess (Arena) | new pairings stop at the moment of the end; games in progress are finished but **do not count in the table** | the game was played fairly, yet its result is lost; it pays not to start a game near the end |
| lichess (Swiss) | rounds, results after the last round | fair, but long and requires showing up for every round |
| chess.com / lichess | huge open "everyone against everyone" arenas | a 900-rated beginner gets 1800-rated opponents at the top of the table all evening |

What is good about them and worth taking: instant pairing without waiting for a round (arena), points for a streak ("fire", lichess),
"berserk" - half the time for an extra point (lichess), tournaments by rating groups (chess.com), announcements and a
countdown to the start, admission by number of games played (against "sandboxes" and new accounts).

### 2. The main fairness rule: "last start" and the result after the last game

An arena has two moments, both visible to the player from the first minute:

* **Last start** - new pairs are created up to it. It is computed from the time control: `end − game duration`, where
  game duration = `2 × (base + 40 × increment)` (the time both players spend on 40 moves). For 3+2 that is 8 min
  40 s: an arena "until 20:00" gives the last pairs at 19:51.
* **Results** - when the last game started before the last start has ended. Every game played counts in the
  table: both for first place and for the one who started at 19:50:59.

Why this and not "pairs until the very end, results when everyone has finished": then a game started at 19:59:59 holds the whole arena
for another 10 minutes, and the finishing time is unpredictable. With a "last start" almost all games finish by the announced
end, and a rare long one (many moves with increment) just delays the results a little - and is still counted.

Additionally:

* **Equal chances at the end.** The player sees "until last start: 4:12". Whoever finishes a game after the last start
  no longer plays - but loses nothing: their points are already in the table.
* **No-show.** Not making the first move within 20 s (bullet) / 30 s (otherwise) is a loss without points for the absent player, the opponent
  gets the points for a win and immediately goes back to the queue; the absent player is removed from waiting until pressing "Play" again.
* **An early draw brings no points.** A draw by agreement before move 10 gives 0 points to both (agreed draws do not feed the
  table); a draw by the rules (stalemate, threefold repetition after move 10, insufficient material) counts as usual.
* **Disconnection.** If the connection is lost, the clock runs as in an ordinary game; if you return, you play on. If you leave the arena, the game
  is played out (or lost on time), no new pairs are created, and the place in the table is kept.
* **Lag.** The server counts time from the moment a move is received and subtracts the measured delay within a quota (as at
  lichess): no more than 300 ms per move and no more than 2 s per game. For bullet this matters more than any geography.
* **Tiebreakers when points are equal:** rating performance in the arena, then fewer games played
  (whoever scored the same points faster ranks higher), then whoever reached the final score earlier.

### 3. Points

* Win 2, draw 1, loss 0 (as now).
* "Fire": after two wins in a row each next win is 4 and a draw is 2; the streak is broken by a draw or a loss (as now).
* "Berserk" (new, optional for the player before the first move): half of the base time for yourself and no increment; a win
  brings +1 point. Not available in the 1+0 pool (there it is a lottery).
* The opponent is not repeated twice in a row; pairs are by closeness of points, then rating; with every 10 s of waiting the permitted difference
  grows, so that nobody waits longer than ~20 s.

### 4. Time controls and duration

The rule: an arena must fit **8-12 games** for an ordinary player, otherwise the table is decided by chance.
Game duration `2 × (base + 40 × increment)`:

| Time control | Game ≈ | Arena duration | Games per player | Comment |
|---|---|---|---|---|
| Bullet 1+0 | 2 min | 30 min | 10-12 | the most popular tournament control on Lichess; duration set by the owner (27.12) |
| Bullet 1+1 | 3.3 min | 45 min | 10-12 | duration set by the owner (27.12) |
| Bullet 2+1 | 5.3 min | 60 min | 9-10 | fairer than 1+0 thanks to the increment; an hour since 27.12 (owner) |
| Blitz 3+0 | 6 min | 60 min | 8-9 | |
| Blitz 3+2 | 9 min | 60 min | 6-7 | the increment removes the "flag" at 1 second; also a Swiss of 7 rounds |
| Blitz 5+0 | 10 min | 60 min | 5-6 | the second most popular tournament control on Lichess |
| Blitz 5+3 | 14 min | 90 min | 6 | the evening "main tournament" and a lane arena; also a Swiss of 6 rounds |
| Rapid 10+0 | 20 min | 120 min | 5-6 | arena |
| Rapid 10+5 | 27 min | — | — | **Swiss only**: 5 rounds, results after the last round |
| Rapid 15+10 | 43 min | — | — | Swiss of 5 rounds, twice a day and on Sundays at 11:00 |

We set an increment everywhere except 1+0: it makes the ending fair (nobody loses on the flag with an extra piece) and hardly
lengthens the arena.

### 5. How many participants and how to group them

**An arena needs no "overall" ceiling:** pairs are created among those waiting, and 30 and 3,000 participants play equally
fast. But in one big open arena weak and strong players meet more often than we would like. So we group
**by strength, not by geography**:

* **Open arena** - for everyone (as now).
* **Arenas by rating group in the control**: up to 1300, up to 1700, up to 2100 - for the mass of players this is the main format
  (at chess.com they are more popular than open ones). The rating is fixed on entry; for the week before the arena - not above the ceiling
  (against "dropping" the rating for prizes).
* **Divisions on overflow**: if the arena has more than 500 active players, the next entrants go into a second division of the same
  arena (its own table, the same time and rules), by rating on entry.

**Why not by country, IP or continent:**

* fairness does not grow from it - strong and weak players are everywhere; lag is cured by a quota (item 2), not by borders;
* IP is unreliable (VPN, mobile networks) and it is extra personal data;
* with our audience, splitting by region would leave 5-10 people in an arena - pairs would wait for minutes.

**Where geography is still needed:** only in the **schedule time**. We have one server (Europe); the main arenas
are set for the evening in Europe/Ukraine (18:00-22:00 Kyiv time), the rest round the clock but less often. If noticeable
audiences appear in America/Asia, we will add "evening" arenas for their time zone, not separate pools. A separate server in a region
makes sense only with a large growth of bullet - and then it is a decision about latency, not about tournaments.

**Admission:** at least 10 rated games in this control (against new accounts and "sandboxes"), no cheating
flag, with a confirmed email for arenas with prizes/titles.

### 6. Schedule at launch and growth

While there are few players, the main danger is **splitting them** across five simultaneous arenas. So:

* **Launch (few players), until 27.12.2026:** every hour a blitz 3+2 (60 min); in an hour a bullet 2+1 (45 min); at
  20:00 Kyiv time an "evening" 5+3 (90 min); once a week a Swiss 15+10 (5 rounds) and once a day a Swiss 10+5 (5
  rounds). No more than two arenas ran at the same time.
* **Many controls (task 48.39, owner request of 27.12.2026).** The owner: the scheduled arenas were nearly all 3+2;
  every conference should offer many different time controls every hour or two - arenas, Swiss events and knockouts -
  with the popular controls more frequent, as on Chess.com and Lichess, "but not 95 to 5". The day of a conference is
  now made of lanes (`arena_schedule.LANES`): a bullet arena every hour (1+0, 1+1, 1+0, 2+1 in turn), a blitz arena
  every hour (5+0, 3+0, 3+2, 5+0, 5+3, 3+2, 5+0, 3+0), every two hours a rapid 10+0 arena or a Swiss (3+2 of 7 rounds,
  10+5 and 15+10 of 5, 5+3 of 6), plus the evening 5+3 and the Sunday Swiss 15+10. Each conference starts the turns
  at another place, so one hour offers different controls in different conferences. Two to six tournaments run at
  once in a conference.
  * **The shares.** Measured on the public Lichess tournament list (`GET https://lichess.org/api/tournament`, standard
    chess, 28.12.2026, 88 tournaments): 1+0 27%, 5+0 16%, 3+0 14%, 10+0 11%, 1+1 9%, 30 s and 15 s bullet 17%
    together, 3+2 and 8+2 2% each, 2+1 1%. Chess.com publishes no such list; its regular live arenas are the same
    family (1|0, 3|0, 3|2, 5|0, 10|0) - an assumption, not a measurement. Regence leaves out the 30 s and 15 s
    bullet (the site offers no such control anywhere: `frontend/src/config/timeControls.ts`) and flattens the rest so the rarest control still
    comes twice a day. Per conference and day: 1+0 12, 5+0 9, 3+2 8 (two of them Swiss), 3+0 6, 5+3 6 (the evening and
    two Swiss among them), 1+1 6, 2+1 6, 10+0 4, 10+5 2, 15+10 2 (+1 on Sundays) - the most popular six times as often as
    the rarest, against 27 to 1 on Lichess. `tests/test_arena_schedule.py` holds these numbers.
  * **Knockouts** need the knockout format of custom tournaments (task 47.6: bracket, mini-matches, armageddon); the
    schedule adds them as a lane slot once that format exists.
* **Growth:** when the average arena stably has more than 40 participants, we add rating groups (up to 1300 / up to 1700 /
  up to 2100) at the same hours; at 500+, divisions.
* **The schedule is corrected from data:** we save the number of participants and games of each arena; once a week we look
  at which slots stand empty.

Announcements: 5 minutes before the start, a notification to those who pressed "remind me"; in the lobby, the nearest arena with a countdown.

### 7. Awards and motivation

* The arena top three get a podium celebration (already there: cup, wreath, confetti, fanfare) and an entry in the profile.
* Titles for streaks: "arena winner", "ten arenas in the top three".
* A monthly table by the sum of arena points in a control (league), without influence on the rating.

### 8. Implementation plan

1. **Fair ending (the main thing):** "last start" by control, results after the last game, arena status
   `closing` ("waiting for the last games"), timers in the interface, no-show, early draw without points, order on equal points.
2. **Admission and groups:** admission by number of games and flag; arenas by rating group; divisions on overflow.
3. **Berserk and lag quota** (the quota is common to all PvP games and is useful outside arenas too).
4. **New schedule and announcements:** controls and durations from item 4, reminders, the nearest arena in the lobby.
5. **Awards:** celebration for the top three, titles, monthly arena league.

Each step is a separate PR with tests; step 1 can be started right after the rules are approved.

### 9. Conferences (owner decision, 17.11)

Five world conferences named after the compass directions from Ukraine; every country in the world is in exactly one. This is a **team
competition on top of the common pool**: pairs in arenas are still by strength from all over the world, but each player's point also goes into
the standings of their conference.

* **Central:** Ukraine, Poland, Moldova, Romania, Slovakia, Czechia, Hungary, Lithuania, Latvia, Estonia, Georgia,
  Armenia, Azerbaijan.
* **Western:** France, Spain, Portugal, Benelux, Switzerland, Austria; all of North and South America.
* **Northern:** Germany, United Kingdom, Ireland, Denmark, Norway, Sweden, Finland, Iceland.
* **Southern:** Italy, Greece, the Balkans, Bulgaria, Turkey, Cyprus, the Middle East, all of Africa.
* **Eastern:** Russia, Belarus, Central Asia, India and South Asia, China, Japan, Korea, Southeast Asia,
  Australia and Oceania.

The remaining countries (small European states and so on) go by the nearest neighbor; the full table of ISO codes is in the code.

* **Membership** - the country in the profile (by IP it is only suggested); it can be changed no more than once per season (against switching to
  the winning team). No country means no conference (the player plays but brings no conference points).
* **Standings:** every arena has a conference table (the sum of points of the conference's best N players, so that a larger audience does not
  win by numbers: N = 10 at the start); a monthly Conference Cup by the sum of arena standings; conference matches
  (team against team, boards by strength).
* **Conference matches (scheme approved by the owner on 18.11):** once a week (Saturday) a match of two conferences in a round-robin
  system (10 pairs - a cycle in 10 weeks); sign-up is open to any player of the two conferences; an hour before the start, those signed up on each
  side line up by rating, board 1 against board 1, the number of boards by the smaller side; on a board two games (with white and
  with black), 5+3, rated; win 1, draw ½, the score is the sum over boards; an evening convenient for both, otherwise the host's evening,
  and the host alternates; the table of the season's matches is on the conferences page.
* **Schedule by conference (owner decision, 17.11):** each conference has a "home" time zone (Central -
  Kyiv, Western - New York, Northern - Berlin/London, Southern - Istanbul, Eastern - Delhi/Beijing); in its evening arenas
  run more often, at night less often. Arenas are open to everyone: if there are few people in their own time zone, a player goes to an arena of another conference,
  and their points still count toward their own.

---

<!-- Was docs/research/supercourse.md until 03.12.2026 -->
## The Big Course: a single study program (design, 15.11.2026)

Development working document. All the study programs from the owner's library (overview:
`docs/RESEARCH.md#review-of-the-owners-study-library-15112026`) are merged into one program and built into what the platform already has.
The course is a **skeleton**: levels, branches, modules and empty cells. The cells are filled gradually - with puzzles, positions,
questions, games from the library (27.1), lessons in the 14.1 format. The texts are our own, in two languages (en, uk); from the books we took
only the topics, the order and the kinds of exercises.

The working title is "The Big Course", at `/learn/course`. It does not replace the existing sections but links them into
one path: a course module can simply lead to the basics, to the mates course, to the endgame trainer, to the vision trainer, to a
path through a puzzle theme or to the repertoire.

### Structure

* **Level** - 6 steps by rating class (the rating guide is approximate and is shown alongside):

  | Level | For whom | Guide |
  |---|---|---|
  | 0. Basics | just learned the rules | — |
  | 1. Beginner | no class → Class IV | up to ~1000 |
  | 2. Class IV–III | | ~1000–1400 |
  | 3. Class III–II | | ~1400–1700 |
  | 4. Class II–I | | ~1700–2000 |
  | 5. Class I – Candidate Master (CM) | | ~2000–2200 |

* **Branch** - a direction within a level: **T** tactics, **M** mate and attack on the king, **E** endgame,
  **S** strategy and pawn structures, **O** opening, **C** calculation, vision and thinking, **G** games and history.
* **Module** - a branch topic at a level (for example, "T2.4 Deflection"). The module code is immutable: `<branch><level>.<number>`.
* **Step (cell)** - the unit of filling. Kinds:
  * `lesson` - a lesson in the 14.1 format (an explanation on our own positions);
  * `demo` - a demonstration of the solution (`/puzzles/demo`);
  * `puzzles` - N puzzles by theme × goal × step (13.4), including from your own games (13.5);
  * `drill` - a 13.7 generator exercise (kind × piece × level);
  * `trainer` - a 16.5/19.x trainer with a level;
  * `endgame` - a position of the 14.4 endgame trainer;
  * `game` - a game from the library (27.1) with "what would you play?" stops (as in 14.7);
  * `guess` - "Guess the master's move" on a game (14.3);
  * `question` - a multiple-choice question (plan, evaluation, structure, "which move is stronger");
  * `play` - a game against an opponent from a given position or a trainer game (19.8);
  * `test` - a timed check of the module.
* A cell has a status: `empty` (only a place in the skeleton), `draft`, `ready`. Empty cells are not shown to the player;
  a module is visible when it has at least a lesson and puzzles.
* **Level exam** - the "class test" (22.0): a fixed set of positions across all branches, timed, the result is
  a profile by branch (skill map 22.1) and the decision "level passed".
* **Programs by year** (22.3) are routes through the course: which modules to take and in what order, week by week.

### What already exists and where it fits

| Existing section | Place in the course |
|---|---|
| Basics `/learn/basics` (14.5, 8 sections, 52 levels) | Level 0, branches T/G entirely |
| Mates course `/learn/mates` (14.6, 20 patterns) | M1–M3: simple patterns at 1–2, the rest at 3 |
| Endgame trainer `/learn/endgames` (14.4, 25 positions) | E0–E3 by difficulty: mates - 0–1, pawns and the square - 1–2, Lucena/Philidor - 3 |
| Courses "Tactics", "Attack on the king", "Endgame: converting" (14.2) | T1–T2, M2, E2 |
| Master games with explanations `/learn/classics` (14.7, 30 games) | Branch G, levels 2–5 |
| Puzzle themes A–L (13.0–13.4), puzzles from your own games (13.5), defense (13.6) | `puzzles` steps in all T, M, E, S modules |
| Generator exercises (13.7) | T0–T1 |
| Vision, memory, counting, blindfold trainers (16.5, 19.1–19.7) | Branch C, all levels |
| Trainer games (19.8) | Levels 0–1: pawn battle, king and pawns, capture the flag |
| Repertoire and starter sets (20.1–20.3) | Branch O, levels 2–5 |
| "Guess the master's move" (14.3) | Branch G, levels 2–5 |

### Program

Below are the modules by level. In parentheses are the existing sections the module uses. The topics are merged from all the courses
of the library; repetitions are combined.

#### Level 0. Basics
* T0/G0. The board and pieces, moves, capture (basics 14.5).
* T0.1. Check and defense against check: moving away, blocking, capturing.
* M0.1. Mate and stalemate: telling them apart; mate in 1 move ("mate in 1" generator).
* E0.1. The simplest mates: with the queen, with the rook (endgame 14.4); the king helps.
* T0.2. The value of pieces and a favorable exchange; capturing an unprotected piece (generator).
* O0.1. How to begin a game: center, development, castling, not moving the queen early.
* G0.1. Trainer games: pawn battle, king and pawns, capture the flag (19.8).
* Level 0 exam.

#### Level 1. Beginner
* T1.1. Double attack (forks by all pieces). T1.2. Pin (absolute and relative). T1.3. Discovered attack and
  discovered check. T1.4. Skewer. T1.5. Defense against threats: "what is threatened?" (13.6).
* M1.1. Mate in 1–2 moves: mixed sets. M1.2. Back-rank mate, smothered mate (mates course).
  M1.3. Attack on f7/f2.
* E1.1. King and pawn against king: the rule of the square, key squares, opposition (14.4).
  E1.2. Queen against pawn. E1.3. Converting an extra piece: exchanges, active king.
* O1.1. Opening principles by example. O1.2. Traps and early mistakes (section H). O1.3. First moves for White and for
  Black (starter sets 20.1 for beginners).
* C1.1. Coordinates, seeing the board (19.2, 16.5). C1.2. Checks, captures, threats (19.7). C1.3. How many moves to a square.
* G1.1. Miniatures: short games with punishment for a mistake (27.9).
* Level 1 exam ("Class IV test").

#### Level 2. Class IV–III
* T2.1. Double check and windmill. T2.2. Intermezzo and intermediate check. T2.3. X-ray and ambush.
  T2.4. Deflection. T2.5. Decoy. T2.6. Destroying the defender, overload. T2.7. Counterblow and unstoppable threat.
  T2.8. Gaining a tempo, invasion. T2.9. Trapping a piece, domination. T2.10. Passed pawn: breakthrough, promotion,
  underpromotion.
* M2.1. Mating patterns: Anastasia, Arabian, Boden, two-bishop mate, epaulette and others (mates course). M2.2. Mate in 3.
  M2.3. Attack on an uncastled king.
* E2.1. Pawn endings: triangulation, outflanking, shouldering, breakthrough. E2.2. Rook endings: Lucena, Philidor,
  rook behind the passed pawn. E2.3. The "wrong" bishop, rook's pawn. E2.4. "Must-know positions" I (27.9).
* S2.1. Open file, seventh rank. S2.2. Outpost. S2.3. Good and bad bishop. S2.4. Weak squares and
  pawns: isolated, doubled, backward. S2.5. Center: open, closed, mobile.
* O2.1. Open games: Italian, Spanish, Scotch (repertoire). O2.2. Your first repertoire (20.1–20.2).
* C2.1. Calculating 2–3 moves blindfold (19.6). C2.2. Who wins the exchange (19.7). C2.3. Candidate moves (27.9).
* G2.1. Master games with stops (14.7). G2.2. "Guess the master's move" (14.3). G2.3. Beautiful games (library).
* Level 2 exam ("Class III test").

#### Level 3. Class III–II
* T3.1. Opening lines (for mate, invasion, double attack). T3.2. Conquering a square. T3.3. Clearing a square and a line.
  T3.4. Interference. T3.5. Blockade. T3.6. Quiet move. T3.7. Combining techniques: two- and three-move combinations.
* T3.8. **Save the game**: stalemate, perpetual check, perpetual attack, perpetual threat, "rampant" piece, fortress, blockade,
  positional draw (27.9).
* M3.1. Sacrifices on h7/h2 ("Greek gift"), double bishop sacrifice. M3.2. Pawn attack, bringing in the rook.
  M3.3. Attack with opposite-side castling. M3.4. Sacrifice for the initiative.
* E3.1. Bishop against knight. E3.2. Opposite-colored bishops. E3.3. Queen endings. E3.4. Practical rook endings:
  activity of the rook and king. E3.5. "Must-know positions" II.
* S3.1–S3.7. **Pawn structures I**: Spanish (e4 against d6), French chain, symmetry in the center,
  Exchange French, "saw", Maroczy, isolated pawn - the plan for both sides, 3–5 sample games from the
  library, "Find the plan", "Recognize the structure" (27.9).
* S3.8. Positional elements: blockade, overprotection, centralization, pawn chain and attack on its base (27.8).
* S3.9. Minority attack, advantage of the two bishops.
* O3.1. Closed games: Queen's Gambit, Slav, Indian defenses. O3.2. Sicilian: typical ideas.
  O3.3. Broadening the repertoire, the opponent's deviations (20.3).
* C3.1. Candidate moves and the tree of variations. C3.2. Calculating forcing lines (checks, captures, threats).
  C3.3. Visualizing long lines (19.6).
* G3.1. Champions' games: history from Steinitz (library + historical opponents 21.5).
* Level 3 exam ("Class II test").

#### Level 4. Class II–I
* T4.1. Forcing combinations: mate, double attack, line attack with preparation. T4.2. Combinations with promotion.
  T4.3. Defense in difficult positions (13.6, hard level).
* M4.1. Attack on a king in the center. M4.2. Attack with same-side castling. M4.3. Defense: counterattack, exchange of
  attacking pieces.
* E4.1. Endgame strategy: active king, weaknesses, the principle of two weaknesses. E4.2. Transition into a won endgame.
  E4.3. Rook against a minor piece, queen against rook. E4.4. Studies for combinational vision (only early
  composers).
* S4.1–S4.7. **Pawn structures II**: hanging pawns, Carlsbad, stonewall, King's Indian chain,
  wedge in the center, Modern Benoni, hedgehog.
* S4.8. Restricting the opponent's pieces and pawns. S4.9. Improving the worst piece, prophylaxis.
  S4.10. Strategic techniques: exchanging a key piece, transferring a piece, seizing a file, opening the position.
  S4.11. Planning: evaluating the position → goal → plan.
* O4.1. Opening and middlegame: a plan from the opening's pawn structure. O4.2. Advanced starter repertoires
  (a skeleton from the owner's library, 27.10).
* C4.1. Calculation technique: calculate to a quiet position, evaluate. C4.2. "Compare two moves".
* G4.1. World Championship matches: key games (library). G4.2. Working on your own mistakes (13.5 + review).
* Level 4 exam ("Class I test").

#### Level 5. Class I – Candidate Master (CM)
* T5.1. Complex combinations, a combination of several ideas. T5.2. Hidden defensive resources.
* M5.1. Attack with a long-term sacrifice of material for the initiative.
* E5.1. Complex rook endings. E5.2. Conversion technique of masters (games from the library).
  E5.3. "Must-know positions" III.
* S5.1. Critical positions: static and dynamic factors, choosing a plan. S5.2. Dynamics and initiative.
  S5.3. Intuition and evaluation of sacrifices. S5.4. Positional sacrifice.
* O5.1. Opening preparation for an opponent. O5.2. New ideas in your own repertoire.
* C5.1. Creative thinking: finding the opponent's idea, prophylaxis. C5.2. Calculation in time trouble (19.7 timed).
* G5.1. Lectures on champions' games (our own texts on library games). G5.2. Self-analysis of played games.
* Level 5 exam ("Candidate Master test").

### How to fill it

* Filling goes cell by cell; each cell has a source of positions (our CC0 puzzle database, a generator, an archive,
  the library, your own position), a text author, a status. For a library game, the cell stores a link to the game and
  the move numbers with stops.
* Checks are as for 14.1 lessons: legality, solvability, uniqueness of the answer where there is only one; texts are in three
  catalogs with identical keys; the moves mentioned in the text are checked against the game (as in 14.7).
* Order of filling: levels 0–2 (beginners are waiting for them), then pawn structures (they already have games), then
  the rest.

---

<!-- Was docs/research/books-library-review.md until 03.12.2026 -->
## Review of the owner's study library (15.11.2026)

Development working document. The project owner gave a folder, "Books to inspire the learning section", on their own
Google Drive for study: books (PDF, DjVu), game databases and study databases (PGN and the closed format of a commercial game database),
the opening repertoire tree, game collections and the full list of files (`full_tree.txt`). The goal is to understand what from it
can be taken into the platform. Nothing from the folder is copied into the repository: games enter our database through the import script
(task 27.2), and everything else is only ideas and methodology.

What came out of it:

* The list of files was parsed completely: 432 folders, 4,922 files, 1.2 GB.
* PGN - selectively: the opening repertoire, pawn structures, "Beautiful games", games from "How to Become a Master".
  The game records in them are bare - only headers and moves, in places someone else's notes with an engine evaluation (we cut them off).
* PDF - imprint data and introductions. These are modern editions (2014-2017) with the rights of compilers and translators.
* DjVu (16 books) were not read: the development machine has no program for this format. Assessed by their titles.
* Study databases in a closed format (`.cbh`, `.cbv`, `.cib`, about 250 databases) cannot be opened with free tools;
  we parsed their chapter titles - they show the structure of the courses.

### The boundary: what we take and what we do not (rule 5 of Part II)

* **We take ideas and methodology**: kinds of exercises, the order of teaching, the classification of techniques, the design of tests. This is not
  protected. We write the texts ourselves in two languages (en, uk), and take the positions as our own (from our CC0 puzzle database, from the archive, from
  generators) or from games.
* **We take games** - moves and headers (players, place, year, result). These are facts. Comments, evaluations and variations
  from the files are cut off at import; our own comments will appear later (task 27.4).
* **The "Beautiful games" collection was compiled by the owner** - it can be taken whole, including the composition of the collection.
* **We do not take**: texts, comments, diagrams, covers, collections of puzzles and exercises from books (a collection is protected
  as a compiled work, even if every position comes from a game), composed problems and studies by modern
  composers, names of commercial programs and databases (rule 5).
* **Names of living chess players** are not used for bot opponents or in advertising; their games in the library are facts.
* **Personal games** (the "PERSONAL GAMES" folder, ~300 PGN, including a child's games, opponents' names; a photo of someone else's
  game collection) - only in the owner's private collection, without publication.

### What is in the folder

| Section | Contents | How we use it |
|---|---|---|
| `# OPENING REPERTOIRE` | The repertoire tree: for White - 26 chapters after 1.e4 (Scandinavian, Alekhine, Pirc, Caro-Kann, French, Russian, Scotch, Spanish, Sicilian: Maroczy, Chelyabinsk, Paulsen, Dragon, Keres, Rauzer, Najdorf); for Black - 35 chapters (Réti, English, queen's pawn openings, Slav with variations, King's Gambit, knight and bishop openings, Four Knights, Scotch, Two Knights Defense, Spanish with the Breyer). The nodes hold `MAIN LINE.pgn` and sample games; large databases of 2-9 MB (~470 MB of PGN in all, with duplicate files in different chapters) | The skeleton goes into advanced starter repertoires (20.1), the games into the library (27.2). The large databases were compiled by the owner while reading the books (decision of 15.11) - into the library publicly |
| `# PAWN STRUCTURES` | 14 structures with sample games (~120): Spanish (e4 against d6), French chain, e4/e5 symmetry, Exchange French, "saw", Maroczy, isolated pawn, hanging pawns, Carlsbad, stonewall, King's Indian chain, wedge in the center, Modern Benoni, hedgehog | Library (public) + the "Pawn structures" module of the Big Course + the structure detector (27.5) |
| `# GAMES` | "Beautiful games" (138, the owner's collection), Capablanca (125), Kasparov (64), Botvinnik (36), Euwe (33), Ivanchuk (2), "How to Become a Master" (4), personal games (~300 PGN and 5 databases), photos of a game collection (171) | Library: "Beautiful games" and master games - public; personal - private; photos - not used |
| `ALL CHESS CHAMPIONS` | Games of 14 world champions from Steinitz to Kramnik: databases in a closed format and 14 zip archives (8 MB) | Library after conversion to PGN (27.3); the history of the champions in the course; new historical opponents (21.5) - only deceased masters |
| `PGN-BOOKS` | ~120 books in the form of study databases: courses on tactics, strategy, endgames, openings, game collections, World Championship matches | Games of the matches and collections go into the library (moves only, 27.3); courses - the structure for the Big Course |
| `CHESS. CLASSICS` and books in the root | Textbooks by Capablanca, Lasker, Nimzowitsch, Réti, Alekhine, Spassky, Fischer; Bloch, Gubnitsky, Ivashchenko, Levenfish, Nikolaev, Panchenko, Seirawan (4 books), Khmelnitsky, Konotop tests (6 levels) | Methodology only |

### What we take: methodology and formats

#### Curricula and levels

* **Levels by rating class.** The Konotop tactics tests are divided into six levels: beginners, Class IV, III, II, I,
  high qualification. For players in Ukraine and the former USSR countries, rating classes are clearer than a rating. We build the levels of the Big
  Course and the level exams (22.0) on this scale, showing a rating guide alongside.
* **A program by years of study** (Chekhov - Arkhipov, Class IV-II; Chekhov - Komlyakov, Class I - Candidate Master). First year:
  getting out of check, mate in 1, 2, 3 moves. Second year: tactical weaknesses of a position, the simplest tactical positions,
  mate in 2-3. The senior stage: restricting the opponent's pieces and pawns, strategic play and planning, calculation
  technique, studies for combinational vision. This is the skeleton of the 22.3 programs.
* **A fine difficulty scale** (Ivashchenko, 11 steps of training in combinations) - within a course level, puzzles go
  by steps, not in one list.
* **An exam with a skill profile** (Khmelnitsky, "Chess Exam"): a test by sections, the result is a profile of strong and
  weak sides and an estimate of the level. A model for 22.0 and the skill map 22.1.
* **A course of 64 lessons** (Gubnitsky, Nikolaev, Rublevsky) - a convenient size for one step of the course.
* **Simple endings first, then the middlegame** (Capablanca): the early course levels begin with the simplest mates
  and pawn endings.
* **Programmed learning** (Fischer): one small step, immediately a question and a check. Suits the "Basics" and
  the 14.1 lessons.

#### Classification of tactics: technique × goal

Kalinichenko's intensive tactics course lays tactics out along two axes. This is stronger than our flat list of themes.

* **Direct strikes**: mate in 1, double attack, simultaneous attack, discovered attack (with check), discovered check,
  windmill, double check, line attack, absolute and relative pin, traps in the opening, passed pawn,
  intermediate move and check, counterblow, zugzwang, invasion, unstoppable threat, ambush, x-ray, gaining a tempo.
* **Drawing techniques**: theoretical draw, stalemate, "rampant" piece, perpetual check, perpetual attack, perpetual threat,
  positional draw, fortress, blockade.
* **Methods with a goal**: opening lines (for mate, for attack, for invasion, for a double attack, for a line attack,
  for trapping the queen, for a discovered check), conquering a square (a mating one, for invasion), deflection (to mate, from the invasion square,
  from the promotion square, of a defender, of a pinning and blocking piece, with a double attack), decoy (into
  mate, into a mating net, into a pin, into a double attack, into a line attack, into a discovered check, into stalemate, into perpetual check,
  onto a critical square, to gain a tempo), destroying the defense, blockade (with mate, with promotion, of the king's route,
  preventive, stalemate), clearing a square and a line, interference (with mating threats, for promotion, pin,
  line of defense, preventive, forced).
* **Forcing variations** of the same: forced mate, forced double attack and so on.

Decision: a second attribute is added to a theme in the registry (`src/services/themes.py`) - the **goal of the technique** (`mate`,
`material`, `promotion`, `invasion`, `draw`, `tempo`). There are few new themes (the list is in 27.8); the rest is covered by
the "theme × goal" combination.

#### New kinds of exercises

* **"Save the game"** - find a draw in a lost position: stalemate, perpetual check, perpetual attack, fortress, blockade,
  "rampant" piece. We have only some of the themes (`perpetual_check`, `stalemate_trick`, `fortress`, `save_by_*`).
* **"Recognize the structure"** - a quick game: position → name of the pawn structure. The structure is determined from the pawns
  automatically; the same detector tags the archive and the library.
* **"Find the plan"** - a position from a sample game of a structure, a choice of the plan from 3-4 options, the review is the continuation of
  the game.
* **"Candidates"** (Kotov, "Think Like a Grandmaster") - before the move, name 2-3 candidate moves; the review shows whether the
  best move was among them.
* **"Miniatures"** (the idea of collections of short games and the encyclopedia of opening mistakes) - a short decisive game from the
  archive, the task is to find the decisive mistake and the punishment. We compile the collection ourselves.
* **"Must-know positions" of the endgame** (the idea of endgame textbooks) - a list of theoretical positions with a
  "mastered" mark, checked against endgame tablebases.
* **Studies for combinational vision** - only studies by composers who died long ago, with an entry in `ATTRIBUTION.md`.
* **Compare two moves** (the idea of creative-thinking textbooks) - which of two moves is stronger and why; the answer is on
  the board.
* **Class test** - a fixed set of positions, timed, the result is an estimate of the level.

#### Positional themes that are not in section L

From the strategy classics (the concepts are common, the explanations are our own): blockade, overprotection, centralization, pawn chain and
attack on its base, restricting the mobility of pieces, advantage of the two bishops, exchange of a "bad" bishop, minority
attack (already there), critical position and choice of plan, prophylaxis (already there).

### What we do not do

1. We do not copy texts, comments, diagrams, collections of puzzles and exercises from books - neither from modern ones nor from
   classical ones: the classics here are in translations and compilations with rights still in force.
2. We do not take composed problems and studies by modern composers.
3. We do not mention in the product the commercial programs and databases from which the files were taken.
4. We do not publish personal games or the photo of someone else's collection.
5. We do not make bot opponents with the names of living chess players.
6. We do not use book covers.
7. We do not open game databases of unknown origin to users. The repertoire databases of this folder were compiled by the owner
   (decision of 15.11) - this does not apply to them.

### Owner decisions (15.11)

* The repertoire databases were compiled by the owner while reading the books - we take them, publicly.
* We convert the study databases of the closed format to PGN ourselves (27.3).
* We write the annotations to the library games ourselves; the owner refines them afterwards (27.4).

### What came out of this in the plan

Sprint 27 in `ToDo.md`: the game library (27.1-27.5), the Big Course (27.6-27.12), new exercises and themes (27.8,
27.9), level exams (together with 22.0). The structure of the course is in `docs/RESEARCH.md#the-big-course-a-single-study-program-design-15112026`.

---

<!-- Was docs/research/library-annotations.md until 03.12.2026 -->
## Library game annotations - design (task 27.4)

Development working document: data model, API, editor and order of work, so that comments on library games
(27.1) can be added without reworking what has already been built.

**State as of 17.11.2026.** Stages 1, 2 and 4 are done: the `library_annotations` table (migration `5c657e5a912e`,
statuses `auto / draft / review / approved`), the annotation in the `GET /library/games/{id}` response (`auto` and `approved` are visible
to everyone, drafts to moderators), the "Mentor comments" panel in the library game viewer
(`frontend/src/components/library/LibraryAnnotationPanel.tsx`) and mentor drafts via the offline script
`scripts/annotate_library.py`. Not done: the editor and version history (stage 3), own texts in two languages (en, uk) on top of the
mentor comments, import of comments from the owner's PGN (stage 5). The questions to the owner at the end of the document
remain open.

Owner decision (15.11): we (development) write the comments, and the owner refines them afterwards. Hence the requirements:
a "draft / owner-verified" status, convenient editing right in the game viewer, and an edit history.

### What an annotation is

An annotation is a set of notes on the moves of one game (`library_games.id`) in one original language with translations:

* **ply note** (`ply` 0...N; 0 is before the first move, the "introduction"): text, a move-quality sign (NAG), a position-evaluation
  sign, arrows and highlighted squares;
* **variation**: a sequence of moves from the position before `ply` (an alternative to the game move), with its own notes and
  nested variations (depth up to 3, as in the classics viewer 14.7);
* **author and status** of the whole annotation: `draft` (our draft) -> `review` (handed to the owner) -> `approved`
  (verified by the owner) -> back to `review` when edited after verification;
* **edit history**: every saved version is a full snapshot (annotations are small, <= 50 KB), with the author and time.

Texts are in two languages (en, uk) (en / uk, project rule 1). We write in one language, the other two are translations marked
"translation not verified"; the viewer shows the interface language and, when a translation is missing, the original with a note.

### Data model (new tables, one migration)

```
library_annotations
  id, game_id → library_games (unique: one annotation per game; several authors - later, in a separate table)
  status: draft | review | approved
  source_language: en | uk | ru
  body: JSON  — the annotation document (below)
  author_id → users, updated_by → users, created_at, updated_at, version (int, optimistic locking)

library_annotation_versions
  id, annotation_id, version, body JSON, status, edited_by, created_at
```

The `body` document (JSON, the schema is checked by a pydantic model and a test):

```json
{
  "intro": {"en": "...", "uk": "...", "ru": "..."},
  "notes": [
    {"ply": 12, "nag": "!", "eval": "+=", "text": {"ru": "..."}, "arrows": [["f3", "e5", "green"]], "squares": ["e5"],
     "variations": [{"moves": ["f6e4", "d2e4"], "notes": [{"index": 1, "text": {"ru": "..."}}], "variations": []}]}
  ],
  "translated": {"en": false, "uk": false}
}
```

* `nag` - only from a short list: `!`, `?`, `!!`, `??`, `!?`, `?!`; `eval` - `=`, `+=`, `=+`, `±`, `∓`, `+-`, `-+`,
  `∞` (symbols, not text - no translation needed).
* Variation moves are UCI, checked by python-chess on save; arrow colors are the same as for the board arrows.
* Limits: <= 400 notes, note text <= 1,000 characters per language, variation depth <= 3.

### API

* `GET /library/games/{id}` - adds `annotation` (only `approved` to everyone; `draft` / `review` to the author,
  moderators and the project owner), without history.
* `PUT /library/games/{id}/annotation` - save the document (moderators); the body is `body` + `version`; if someone else has a newer
  version, 409 with the current version (the "do not overwrite someone else's work" rule).
* `POST /library/games/{id}/annotation/status` - change the status (`review` by moderators, `approved` by the owner).
* `GET /library/games/{id}/annotation/versions` and `.../versions/{n}` - history and a snapshot.
* `GET /library/annotations?status=review` - the owner's review queue.
* PGN (`/games/{id}/pgn`) returns comments `{…}`, NAGs `$1…$6` and variations `( … )` in the requested language.

The engine is not called (rule 2 is not affected); the mentor draft is computed in advance by an offline script.

### Editor and viewer

* **Viewer** - the existing `GameViewer` in `library` mode: under the board the note text of the current move, the sign next to the move
  in the move list, variations as nested lines in the list (as in the classics 14.7), arrows and squares on the board.
* **Editing** (moderators) - a "Comment" button in the same viewer: a text field for the current move, a choice of NAG and
  evaluation, arrows drawn with the right mouse button (as in analysis), "Add variation" - the next move on the board goes into a variation.
  Saving is by an explicit button; the draft is not lost in the browser (localStorage, as in the repertoire editor).
* **Owner queue** - a list of games with status `review`, the difference from the last verified version by notes.

### Mentor drafts

For each game an offline script (`scripts/draft_annotations.py`) builds a draft the same way as the classics explanations
14.7: engine evaluation per move (through `get_engine_pool`), detector 11.1 motifs and positional features, texts assembled
from the `coach.*` keys in two languages (en, uk). Only "moments" go into the draft: mistakes (evaluation drop >= 150 cp),
the best move in a critical position, detector tactics, a change of pawn structure (27.5). Such a draft is `draft`,
the author is the service user "Mentor"; after that we edit it and the owner verifies it.

### Order of work

1. Model, migration, pydantic document schema, `GET` with the annotation and `PUT` with a version; schema and permission tests.
2. Viewer in `GameViewer`: notes, NAGs, variations, arrows; PGN export.
3. Editor in the viewer, version history, statuses and the owner queue.
4. Mentor draft script for the "Beautiful games" and "Champions' games" collections, then the rest.
5. Import of comments from the owner's PGN (if the file contains `{…}` and variations, save them as a draft instead of
   discarding them, as the 27.2 import does now).

### Questions for the owner (they do not block stages 1-3)

* Besides the owner, who can mark "verified" (is another reviewer needed)?
* Are comment author credits needed for the reader, or is "regence comments" enough?

---

<!-- Was docs/training/tactical-themes.md until 03.12.2026 -->
## Catalog of tactical techniques and exercise themes

Development working document (in English). This is the **registry of themes** from which puzzles, lessons, trainers,
the player's "weak spots map" and the selection of exercises are built. The catalog is extensible: new themes and puzzles are added as
development proceeds, without breaking what is already done (the procedure is at the end of the document).

### How a theme is structured

Each theme has:

* a **code** (`snake_case`, English) - an immutable key in the database, API and message catalogs;
* a **name and explanation** in two languages (en, uk) - in the catalogs (`themes.<code>.name`, `.short`, `.explain`), not in code;
* a **section** (A-L below) and a **parent** (for example, "knight fork" → "fork");
* a **tagging source**: the motif detector (task 11.1) - `D`; a tag of the open lichess puzzle database - `L` (the correspondence of
  tags is checked at import, task 13.1); manual tagging only - `M`;
* a **goal** (task 27.8): `mate`, `material`, `promotion`, `invasion`, `draw`, `tempo` - the "technique × goal" classification.
  A theme has a goal set when the technique serves a single goal (mates, "save the game", passed pawns); for the others the puzzle sets it:
  the puzzle's goal is derived from its themes (mate > draw > promotion > material), and training by technique accepts `goal`;
* **steps**: 1 - introduction (the technique in pure form, 1 move), 2 - consolidation (2-3 moves, one obstacle),
  3 - combined with another technique, 4 - master (long calculation, a quiet move, the opponent's defense);
* a **minimum of puzzles** for each step to launch the theme (by default 25 / 25 / 20 / 15; a theme without the minimum
  does not appear in the "by theme" selection, but its puzzles take part in mixed selections).

### A. Double attack

| Code | Technique | Tagging |
|---|---|---|
| `fork` | Fork - one piece attacks two targets | D, L |
| `fork_knight` | Knight fork (including the "family" fork - king, queen, rook) | D |
| `fork_pawn` | Pawn fork | D |
| `fork_bishop` | Bishop fork | D |
| `fork_rook` | Rook fork | D |
| `fork_queen` | Queen fork (including a mate threat + a piece) | D |
| `fork_king` | King fork | D |
| `double_attack` | A double threat by different means (a move creates two threats, not necessarily with one piece) | D, M |
| `double_check` | Double check | D, L |

### B. Line strikes

| Code | Technique | Tagging |
|---|---|---|
| `pin` | Pin: absolute (against the king) and relative | D, L |
| `pin_exploit` | Exploiting a pin - attacking the pinned piece | D |
| `skewer` | Skewer (a line strike through a piece) | D, L |
| `x_ray` | X-ray - acting through a piece | D, L |
| `discovered_attack` | Discovered attack | D, L |
| `discovered_check` | Discovered check | D |
| `windmill` | "Windmill" - a series of discovered checks | M |
| `battery` | Battery: queen + rook / queen + bishop, doubling rooks | D |

### C. Removing the defense

| Code | Technique | Tagging |
|---|---|---|
| `remove_defender` | Destroying the defender | D, L |
| `deflection` | Deflection - the defender is led away from its post | D, L |
| `decoy` | Decoy - the opponent's piece is forced onto a fatal square | D, L |
| `overload` | Overload - one piece defends two things | D |
| `undermining` | Undermining - a strike at the base of the defense (often with a pawn) | M |
| `interference` | Interference with the line of defense | D, L |
| `clearance` | Clearing a square or a line (by a sacrifice or a tempo) | L, M |
| `intermezzo` | Intermediate move | L |
| `quiet_move` | A quiet move in a combination | L |
| `desperado` | Desperado piece - sells itself as dearly as possible | M |
| `hanging_piece` | Hanging piece - capture it or defend it | D, L |

### D. Trapping, restriction, special positions

| Code | Technique | Tagging |
|---|---|---|
| `trapped_piece` | Trapping a piece | D, L |
| `domination` | Domination - the piece has nowhere to go | M |
| `zugzwang` | Zugzwang | L |
| `perpetual_check` | Perpetual check (a rescue) | M |
| `stalemate_trick` | A stalemate rescue combination | M |
| `fortress` | Fortress | M |
| `en_passant` | En passant capture in tactics | L |
| `castling_tactic` | Tactics with castling (long castling with check, a ban on castling) | L, M |
| `perpetual_attack` | Perpetual attack on a piece (a rescue, the goal is a draw) | M |

### E. Pawns

| Code | Technique | Tagging |
|---|---|---|
| `promotion` | Promotion | L |
| `underpromotion` | Underpromotion (to a knight - with check/fork, to a rook/bishop - avoiding stalemate) | L |
| `pawn_breakthrough` | Pawn breakthrough | M |
| `pawn_race` | Pawn race | M |
| `advanced_pawn` | A far-advanced pawn as an attacking force | L |
| `passed_pawn_support` | Supporting/stopping a passed pawn | M |

### F. Mating patterns

| Code | Pattern | Tagging |
|---|---|---|
| `mate_in_1` … `mate_in_5` | Mate in N moves (general calculation training; `mate_in_5` - 5 or more, like the database tag `mateIn5`) | L, D |
| `back_rank_mate` | Back-rank mate | D, L |
| `smothered_mate` | Smothered mate | L |
| `anastasia_mate` | Anastasia's mate (knight + rook on the edge) | L |
| `arabian_mate` | Arabian mate (rook + knight in the corner) | L |
| `boden_mate` | Boden's mate (two bishops crossing) | L |
| `double_bishop_mate` | Double bishop mate in an attack | L |
| `dovetail_mate` | Dovetail mate | L |
| `epaulette_mate` | Epaulette mate | M |
| `hook_mate` | Hook mate (rook + knight + pawn) | L |
| `opera_mate` | Opera mate (rook + bishop on the edge) | M |
| `legal_mate` | Légal's mate | M |
| `greco_mate` | Greco's mate | M |
| `damiano_mate` | Damiano's mate | M |
| `lolli_mate` | Lolli's mate | M |
| `pillsbury_mate` | Pillsbury's mate | M |
| `morphy_mate` | Morphy's mate (bishop + rook) | M |
| `blackburne_mate` | Blackburne's mate | M |
| `corridor_mate` | Corridor mate | M |
| `queen_kiss_mate` | "Queen's kiss" - a mate by the queen right next to the king with support | M |
| `vukovic_mate` | Vuković's mate (rook + knight) | L |

### G. Attack on the king

| Code | Technique | Tagging |
|---|---|---|
| `greek_gift` | Bishop sacrifice on h7/h2 | M |
| `double_bishop_sacrifice` | Sacrifice of two bishops on h7 and g7 | M |
| `f7_f2_attack` | Attack on f7/f2 (including early) | L |
| `exposed_king` | Attack on an exposed/uncastled king | L |
| `kingside_attack` / `queenside_attack` | Attack on the castled position | L |
| `rook_lift` | Bringing a rook in along the rank | M |
| `pawn_storm` | Pawn storm with opposite-side castling | M |
| `sacrifice` | Sacrifice in general (material for an attack) | L |

### H. Opening traps and mistakes

| Code | Technique | Tagging |
|---|---|---|
| `opening_trap` | A trap in the opening (general theme) | M |
| `early_queen` | Punishing an early queen development | M |
| `trap_noahs_ark` | "Noah's Ark" - trapping a bishop with pawns | M |
| `trap_fishing_pole` | "Fishing pole" | M |
| `trap_elephant` | "Elephant trap" | M |
| `trap_lasker` | Lasker's trap | M |
| `trap_scholars_mate` | Scholar's mate and the defense against it | M |
| `development_lag` | Punishing a lag in development | D, M |

### I. Defense (puzzles "for the defender")

| Code | Technique | Tagging |
|---|---|---|
| `find_the_threat` | Find the opponent's threat (what does he want?) | D |
| `defensive_move` | The only defense | L |
| `counterattack` | Defense by counterattack | M |
| `save_by_perpetual` | Rescue by perpetual check | M |
| `save_by_stalemate` | Rescue by stalemate | M |
| `blunder_check` | "Don't blunder": of three natural moves only one does not lose | D |

### J. Endgame technique

| Code | Technique | Tagging |
|---|---|---|
| `opposition` | Opposition (direct, distant, diagonal) | M |
| `triangulation` | Triangulation | M |
| `square_rule` | The rule of the square | M |
| `key_squares` | Key squares | M |
| `outflanking` / `shouldering` | Outflanking, shouldering | M |
| `lucena` | Lucena position | M |
| `philidor_position` | Philidor position | M |
| `rook_behind_passer` | Rook behind the passed pawn | M |
| `wrong_bishop` | The "wrong" bishop | M |
| `opposite_bishops` | Opposite-colored bishops (defense) | M |
| `rook_vs_minor` | Rook against bishop or knight (defense) | M |
| `basic_mates` | Mate with the queen, rook, two bishops, bishop and knight | M |

### K. Calculation and combining techniques

| Code | Technique | Tagging |
|---|---|---|
| `combination` | A combination of two or more techniques (a puzzle has several themes) | L, D |
| `long_calculation` | A long forcing variation (5+ moves) | L |
| `equality` | A "save yourself" puzzle: the best move leads to equality | L |
| `candidate_moves` | Find all strong candidate moves | M |
| `tempo_gain` | Gaining a tempo: a useful move with a threat | M |
| `unstoppable_threat` | Unstoppable threat (a quiet move with no defense) | M |
| `critical_position` | Critical position: the moment where the game is decided | M |

### L. Positional themes ("choose a plan" exercises)

| Code | Theme | Tagging |
|---|---|---|
| `outpost` | An outpost for a knight | M |
| `open_file` | Seizing an open file | D |
| `seventh_rank` | Rook on the 7th rank | D |
| `bad_bishop` | Bad bishop, exchanging "good for bad" | M |
| `weak_squares` | Weak squares, "holes" | M |
| `isolated_pawn` | Playing against / with an isolated pawn | M |
| `minority_attack` | Minority attack | M |
| `piece_improvement` | Improving the worst piece | M |
| `prophylaxis` | Prophylaxis | M |
| `exchange_choice` | Which exchange is correct | M |
| `blockade` | Blockade of a passed or isolated pawn | M |
| `overprotection` | Overprotection of a key point | M |
| `centralization` | Centralization of pieces | M |
| `pawn_chain` | Pawn chain and attack on its base | M |
| `restriction` | Restricting the opponent's pieces and pawn breaks | M |
| `bishop_pair` | Advantage of the two bishops | M |

### How to add

1. **A new theme**: an entry in the registry `src/services/themes.py` (code, section, parent, tagging sources, lichess
   tags, detector codes) + the keys `themes.<code>.name / .short / .explain` in all three catalogs
   (`frontend/src/i18n/messages/*.ts`; the explanation is 2-4 sentences, as a coach to a student) + a row in this document.
   `tests/test_themes.py` checks the codes, sections, parents, texts in two languages (en, uk) and that the theme is present here.
   The client receives the registry through `GET /api/v1/themes`; a theme without texts is simply not shown by an old client.
2. **New puzzles**: import from the open database by tag (`L`), automatic tagging by the detector (`D`) or a file
   of manual puzzles in the repository (`M`: FEN, solution, themes, step, source). A check script (in CI): the moves are legal,
   the solution is unique (the engine offline: the best move leads the second by >= 200 cp or is the only one leading to mate),
   the stated theme is confirmed by the detector where it can see it.
3. A theme enters the "by theme" selection when the minimum of puzzles per step is reached; until then, only in mixed selections.

---

<!-- Was docs/research/bot_phase_profile.md until 03.12.2026 -->
## Strength profile of the historical bots by game phase

Script: `scripts/measure_bot_phases.py` (bot against itself, Stockfish depth-10 evaluator; 3 games per bot, losses capped at 1000 cp).
Table cell: average loss in centipawns / share of moves with a loss >200 cp / share of moves with a loss >100 cp.
Full table: below.

### Findings
- The profile is **uneven**: from move 21 on, the average loss for most bots is 50-75 cp, blunders >200 cp are 5-9% of moves, mistakes >100 cp are 15-22%; in the book and the first moves it is 6-30 cp.
- Even exceptions: `lasker` (10/33/37), `tal` (8/14/30) - their losses are small in every phase.
- The growth of losses after the book is a consequence of Stockfish move selection at UCI_Elo without an error model by rating and phase.
- The sample is small (3 games), so the figures are indicative; acceptance requires a run of at least 50 games per bot.

Conclusion for the regence-engine own engine: the error model must be uniform across the whole game (task M11).

### Full table

| bot | moves | from book | moves 1-8 | moves 9-20 | moves 21+ |
|---|---|---|---|---|---|
| alekhine | 238 | 17 | 22 cp / 2% / 4% | 23 cp / 0% / 3% | 61 cp / 6% / 19% |
| anderssen | 224 | 40 | 29 cp / 2% / 4% | 31 cp / 4% / 12% | 59 cp / 8% / 23% |
| botvinnik | 359 | 36 | 12 cp / 0% / 0% | 45 cp / 3% / 8% | 70 cp / 7% / 14% |
| capablanca | 308 | 38 | 13 cp / 2% / 2% | 43 cp / 8% / 15% | 53 cp / 3% / 14% |
| chigorin | 269 | 46 | 13 cp / 0% / 0% | 53 cp / 4% / 22% | 67 cp / 7% / 17% |
| labourdonnais | 231 | 30 | 20 cp / 2% / 4% | 62 cp / 10% / 19% | 53 cp / 4% / 11% |
| lasker | 282 | 25 | 10 cp / 0% / 0% | 33 cp / 3% / 10% | 37 cp / 3% / 9% |
| marshall | 229 | 24 | 20 cp / 0% / 6% | 47 cp / 3% / 17% | 76 cp / 9% / 19% |
| morphy | 282 | 37 | 30 cp / 2% / 8% | 50 cp / 6% / 18% | 54 cp / 2% / 15% |
| nimzowitsch | 362 | 23 | 16 cp / 2% / 2% | 43 cp / 4% / 14% | 53 cp / 5% / 10% |
| paulsen | 262 | 38 | 11 cp / 0% / 0% | 38 cp / 1% / 7% | 75 cp / 8% / 16% |
| petrosian | 325 | 38 | 19 cp / 2% / 2% | 46 cp / 0% / 19% | 40 cp / 2% / 10% |
| philidor | 306 | 24 | 14 cp / 0% / 0% | 32 cp / 1% / 10% | 69 cp / 8% / 15% |
| pillsbury | 274 | 29 | 21 cp / 2% / 2% | 36 cp / 1% / 12% | 65 cp / 5% / 17% |
| reti | 293 | 31 | 22 cp / 2% / 8% | 30 cp / 1% / 8% | 52 cp / 3% / 14% |
| rubinstein | 336 | 45 | 6 cp / 0% / 0% | 39 cp / 3% / 10% | 64 cp / 6% / 19% |
| staunton | 319 | 40 | 13 cp / 0% / 2% | 47 cp / 1% / 11% | 46 cp / 3% / 10% |
| steinitz | 293 | 25 | 31 cp / 4% / 6% | 56 cp / 7% / 22% | 64 cp / 6% / 20% |
| tal | 379 | 44 | 8 cp / 0% / 0% | 14 cp / 0% / 1% | 30 cp / 2% / 7% |
| tarrasch | 282 | 39 | 9 cp / 0% / 0% | 40 cp / 1% / 11% | 61 cp / 5% / 16% |
| tartakower | 274 | 26 | 15 cp / 0% / 2% | 47 cp / 6% / 15% | 73 cp / 6% / 18% |
| zukertort | 290 | 24 | 20 cp / 0% / 2% | 29 cp / 1% / 11% | 70 cp / 6% / 22% |

(phase cell: average loss / blunders >200 cp / mistakes >100 cp)

---

<!-- Was docs/research/reference-program-analysis.md until 03.12.2026 -->
## Analysis of a reference chess training program (2007)

Development working document. The project owner provided an installed copy of a classic commercial
chess training program from 2007 (the "grandmaster" edition release, Russian localization) for study. Studied: the user
manual (44 pp.), the ReadMe, the curriculum (`Curriculum.dat`), the lesson format (`*.tut`), 188 opponent personality files,
76 opening books, game databases, endgame tablebases, wallpapers, skins, previews of 56 piece sets, mini-games.

### The boundary: what we take and what we do not (rule 1 of Part II)

* **We take ideas and mechanics** - they are not protected: kinds of exercises, the structure of lessons, opponent character parameters,
  kinds of hints, tournament formats, design principles.
* **We take nothing from the contents**: the name of the program and its engine, the names of modes and mini-games, the names of trainers on
  the study materials, the lesson texts, the comments on games (there are 8,454 in `ClassicGames.pgn`), the collections of puzzles and games,
  the names and biographies of personalities, the voice-over, images, wallpapers, 3D models, icons, its own game database (closed
  format) and the endgame tablebases. Nothing from the program's folder is copied into the repository.
* The moves of historical games are common knowledge; if a game is needed, it is taken from open PGN collections, and
  we write the comments ourselves.

### 1. Modes and overall structure

Three sections of the main menu: **Play** (training with hints and takebacks; rated without hints;
from a given position; tournaments; online; local network), **Learn** (academy courses, openings, database, famous
games) and **Fun** (a children's corner: a simplified interface, animated pieces, weak opponents,
puzzles, mini-games, basics). On first launch a beginner lands in "learning mode" - the rest opens after the
first lesson. When a profile is created, age and experience give the starting rating estimate; for the first 20 rated games the
rating is "provisional" (it changes quickly).

### 2. Opponents (188 personalities)

A personality is 40 numeric parameters. The recognized fields and their ranges across all 188 files:

| Parameter | Range | Median | Ours |
|---|---|---|---|
| Rating | 1–2724 | 1582 | `target_elo` |
| Attack ↔ defense | −100…+100 | 0 | `aggression` |
| Strength, % | 0–100 | 38 | via `target_elo` |
| Randomness | 0–100 | 1 | `randomness` |
| Search depth | 1–14 | 6 | derived from strength |
| **Attitude to draws** | −500…+500 | 0 | **none** |
| Material ↔ position | −100…+100 | 0 | indirectly, via weights |
| Center control (own/opponent's) | 0–200 | 100 | `center_control` |
| Mobility (own/opponent's) | 0–200 | 100 | `mobility` |
| King safety (own/opponent's) | 0–185 | 100 | `king_safety` |
| **Passed pawns (own/opponent's)** | 0–200 | 100 | **none** (inside `pawn_structure`) |
| Pawn weakness (own/opponent's) | 0–200 | 100 | `pawn_structure` |
| Piece values (own/opponent's) | Q 10–150, R 10–90, B/N 10–80, P 5–30 | 90/50/30/30/10 | `piece_values` (own only) |
| Opening book | 76 books | — | the historical bots' books |

Conclusions:

* **There are many weak opponents**: 59 of 188 are below 1200, 50 are 1200–1800, 24 are 1800–2400, 55 are 2400 and up. We have 10
  archetypes (~700–2200): there are too few opponents for beginners.
* "Attitude to draws" (some gladly accept a draw, others never agree) is a noticeable character trait
  that we lack. Separate "own/opponent's" weights differ in only 26 of 188 - the benefit is small.
* Each personality has a biography, and the selection window has a filter by type, age, rating.
* **Opening books as characters**, not only the books of players: a "trapper" (sets opening traps) and a "trap victim"
  (falls into them), early queen development, gambit, drawish, "likes captures", "knights only", "pawns only",
  unconventional, "quickly losing", weak, strong, books of different depth. An opponent who deliberately
  falls into traps is a ready-made exercise for a beginner.
* The actual rating of a character depends on the computing power - for us strength is measured by calibration (task 10.4).

### 3. The mentor and hints during the game

* **Visual trainer** (turned on in training): arrows - all legal moves (blue), captures (red:
  thin - exchange, thick - material gain), defenses (green), pins and reverse pins (red dotted line),
  checks and mates (purple); pieces - isolated and passed pawns shown semi-transparent; squares - safe (green) and
  dangerous (red) for the selected piece, board coverage by both sides; opening moves - circles of different
  fill by popularity. A key switches the hints to the opponent's side - "what will he answer me?".
* **A three-step hint**: the square to go to → which piece → the move itself (for us - task 11.4).
* **"Advice"**: the player sets a thinking time, and the program explains the move aloud.
* **Blunder warning**: a pop-up "Why?" (explanation), "Take back the move", "I disagree"; the sensitivity
  threshold is adjustable.
* **"Find mate"**: the player sets the depth, the program searches for mate and shows the line.
* **Auxiliary board**: during a game you can switch to a copy of the position and play out variations for both sides
  while the opponent thinks.
* **Game summary**: an overall evaluation, the type of game - "domination", "decided by a mistake", "equal" (more than 40% of moves
  equal), "seesaw" (the advantage passed from one side to the other); the opening, rating change, a graph, a **recommended
  next opponent** and a "play him" button.

### 4. Learning

* **Lesson format** - a script synchronized with the board: a position (FEN), pieces appearing, a sliding move, arrows,
  square highlighting, a "ghost" piece (where it could go), pauses, voice-over of every line. A question in a lesson: the correct
  move, a **separate response to each specific wrong move** ("there is a better move" / "this is not what we are looking for") and
  a continuation after the computer's reply ("now play the continuation").
* **Curriculum**: courses for beginners (the board, each piece, a survey of pieces, check and mate, stalemate, castling, en passant,
  promotion, notation, piece values, opening principles, development of each piece, pawn structure,
  passed pawns, pins, forks, discoveries, defense, planning, tournament play) - each lesson has 1-5 control
  "exams"; for intermediate players - "first moves" (what to play as the first, second, third, fourth move for White and for
  Black), five main topics, tactics and position, endgame; for strong players - master games with guessing and
  puzzle problems. A separate children's course with the same content.
* **Generator exercises** (a "type × piece" matrix, levels, time and records): capture an unprotected piece, find
  a fork, find a check, pin a piece, a safe move, avoid mate, mate in 1, mate in 2 - for the queen, rook, bishop, knight
  and a random piece.
* **Technical mates against the computer** with a move limit: with the queen (20), rook (14), two pawns (30), king and
  pawn (30), bishop and knight (20), two bishops (20), queen against knight, rook against knight, queen against rook.
* **Memorizing a position** - three steps: 4-6, 7-12, 13-24 pieces.
* **Diagnostic exam** - 10 tests by section (mate, discovered moves, tactics, mistakes, endgame I and II,
  defense, strategy I-III), the questions are a move on the board or a choice of answer; the result is an "exam rating",
  which does not change the game rating. Separately - an endgame exam of 50 positions.
* **Guess the master's move**: a position from the move into the middlegame, the opening moves are given; the player is offered a **list
  of candidate moves**; points for the exact move, fewer for a close one, a penalty for a bad one; after the game - **additional
  questions**; the result is compared with the masters' level.
* **Courses with a review of the author's own games** - stories from tournaments with a conclusion ("tug-of-war", "more pins",
  "the exchange", "dark squares", "space in front and behind", "the opponent's time"): study material in the form of a story about a
  game. The topics (not the texts) suit our lessons.
* **Openings**: line training (first a demonstration with comments, then a repeat; a hint lowers the "accuracy"),
  an encyclopedia (2,200 lines; when a piece is selected, the squares of its opening moves are marked), an editor of your own opening book.

### 5. Games and database

* **Famous games** (about 830, 1619-2007) with an introduction to each and comments on the moves; keyword
  search.
* **Database** (~800 thousand games): a "who / where / when" search, advanced search, position search, a position tree.
  **Collections by amusing features**: the shortest games, the most checks, the longest series of captures, the most
  peaceful (without captures), the most promotions, "pawn wars" (the most passed pawns), "triumphant draws" -
  stalemate.

### 6. Tournaments and competitions

* **Career**: more than 50 ready-made tournaments of growing difficulty; half are hidden and open for a place in the top three
  of prizewinners. A custom tournament: round-robin or Swiss, rated or not, time control, the rating range of
  opponents in words ("my level", "grandmaster") or in numbers, opponents random or chosen. In a tournament
  you can watch the bots' games against each other or learn only the result.
* **Online** (for our sprint 17): a "ladder" with movement rules (a lower-ranked winner rises by
  half the distance, a higher-ranked one by one position; two games with each opponent with different colors), teams and a
  yearly league with a points table for the result taking rating differences into account, simultaneous exhibition sessions, correspondence
  play, offline messages, friends and an ignore list, a broadcast lesson: the teacher draws arrows in 8 colors, highlights
  squares, places "ghost" pieces, asks multiple-choice questions with a timer, and students vote with a move.

### 7. Time control and game rules

Moves in minutes, seconds per move, all time for the game, Fischer, no limit, an **"hourglass"** (time passes to the
opponent); **separate time** for the sides (a time handicap); a material handicap; **blindfold play** as a game option.
A draw offer only on your own move and no more than once per move; "force to move" a thinking opponent;
adjourn a rated game.

### 8. Design

* **Wallpapers** - tiles with a barely noticeable embossed pattern (hieroglyphs, a Celtic knot, an old map, a manuscript,
  a circuit board, Bauhaus pieces, marble, cracked stone) in two palettes: a deep blue-teal and a light
  parchment. The background does not compete with the board.
* **Piece sets and boards** (56): 2D concepts - "school blackboard" (chalk on green), "newspaper" (a diagram as in a magazine),
  neon, stained glass, "old paper", a strict gray "expert", cartoon, "paints"; materials - glass, metal,
  marble, ceramic, wood of different species; historical replicas - Lewis chessmen (12th c.), Mongolian, Egyptian,
  "sultan", replicas of tournament sets of different eras; mechanical, "modern". Boards - green/cream, blue/white,
  red/cream, purple, turquoise.
* Some sets and skins are **unlocked by wins** in rated games.
* **Sounds** - themed sets matching the piece set; voice announcement of moves; "sliding" pieces (animation of the
  opponent's move) can be turned off.
* Board settings: show moves by highlighting or by an arrow, moving in two clicks instead of dragging, "quick move"
  (a click on a square where only one piece can go), display of captured pieces (by kind / by order / by
  value), a choice of 30 player avatars.

### 9. Chess variants (online)

12 variants: including Marseillais (two moves in a row), progressive (each move one longer), "knight in the
pocket", Kriegspiel (the opponent's pieces are not visible). For us - the "Backlog" (a different engine is needed).

### 10. What follows from this for regence

The comparison with the roadmap and the new tasks are in `ToDo.md` (marked "from the analysis of the reference program"). In short:
much is already planned (the mentor, hints by steps, the ladder, tournaments, puzzles, school, "guess the master's move",
memory and vision trainers, the opening repertoire, design themes); what is new - generator exercises, a game summary
with an opponent recommendation, visual trainer modes, a diagnostic exam, beginner training opponents and book
characters, attitude to draws, a tournament career with unlocking, amusing game collections, a first entry with a level estimate,
the hourglass and time handicap, an auxiliary board, "find mate", board settings, unlockable themes.


### 11. Second study (23.12.2026)

The owner passed on the report of a second study of the same kind of program and a list of basic endgames to play out.
Both stay outside the repository, under the boundary above. Checked against the code and `ToDo.md`, most of what the
report describes was already built after the first analysis. What it added is sprint 53 of `ToDo.md`:

* classical endgame positions the trainer lacks: the named rook-ending defences, queen against a pawn on the seventh,
  the Centurini position, the Philidor and Cochrane positions of rook and bishop against rook, and practical endings;
* spaced repetition of endgames, playing the other side after a win, and step-by-step teaching of the bishop-and-knight
  mate;
* lessons on tactics that fail (a false fork, a false pin), on notation, the bishop pair and the queen as a poor
  blockader, and two endgame lessons;
* a pre-move checklist trainer, a course on the psychology of learning and competing, and a printable certificate for
  the basics course;
* new puzzle genres: helpmates, retro (proof-game) puzzles and more studies;
* an attention mini-game with hidden mines that a double attack clears;
* previewing the opponent's replies to a planned move, switching sides in a casual bot game, the rating change shown
  before a rated game, a position search over whole games, and a glossary of chess terms for players;
* antichess, added to the variants in the backlog.

Not taken: an analysis board during a rated game (rule 2 of `CLAUDE.md`, fair play).

---

<!-- Was docs/research/navigation-benchmark.md until 03.12.2026 -->
## Navigation benchmark: where things live on other chess sites and on ours

Development working document. Goal: a full inventory of the menus and page layouts of reference chess sites next to
our own, so that the owner can decide what to rearrange or add. **This is not a plan to copy anyone**: we record
structure (which sections exist, how they are grouped, how much room they get), then decide for ourselves.

Sources:

| Site | Material | Status |
|---|---|---|
| Lichess | Owner's screenshot collage, 1919 px wide, signed-in account, 25.11.2026 | Done (sections 1, 4) |
| Chess.com | Owner's screenshot collage, 2559 px wide, signed-in account, 28.11.2026 | Done (section 2) |
| ChessTempo | Same kind of collage, promised by the owner | Pending (section 3) |
| Regence | Local `dev` (`12630b0`), Playwright at 1920×1080, guest and a fresh signed-in player, 26.11.2026 | Done (section 4) |

The boundary is the same as in `reference-program-analysis.md`: ideas, grouping and proportions are not protected;
names of branded modes, texts, icons and art are, and we take none of them.

Sizes below are measured on the screenshots and are approximate (±10 px); percentages are of a 1920 px viewport.

---

### 1. Lichess

#### 1.1 Header

One row, about 60 px high. Left: logo + wordmark. Then six section menus that open on hover, plus a highlighted
"Donate" link. Right: search, friends, challenges (crossed swords), notifications, account name.

| Menu | Items (in order) |
|---|---|
| **Play** | Create a game · Arena tournaments · Swiss tournaments · Simultaneous exhibitions |
| **Puzzles** | Puzzles · Puzzle themes · Puzzle dashboard · Puzzle Streak · Puzzle Storm · Puzzle Racer |
| **Learn** | Chess basics · Practice · Coordinates · Study · Coaches |
| **Watch** | Broadcasts · Lichess TV · Current games · Streamers · Video library |
| **Community** | Players · Friends · Teams (clubs) · Forum · Blog |
| **Tools** | Analysis board · Opening explorer · Board editor · Import game · Advanced search |
| *(link)* | Donate |

Every menu has 4–6 items; nothing personal (inbox, settings) is in them.

#### 1.2 Account menu (click on the name)

Profile · Inbox · Preferences · Sign out. Below a divider: Language ▸ · Sound ▸ · Theme ▸ · Board ▸ · Piece set ▸
(each a submenu). Footer: ping and server latency with a signal-bar indicator.

Four navigation items in total; appearance lives here as quick submenus instead of a separate page.

#### 1.3 Home page (signed in)

Content box ≈ 1750 px centred (≈ 80 px side margins), three columns **≈ 22% / 45% / 22%**:

* **Left (≈ 420 px):** live streamers (2–3 lines, "Streamers »"); tournament cards "playing now / starts in N min"
  (2 cards); a short "free, open source, no ads" blurb.
* **Centre (≈ 865 px):** tabs **Quick pairing · Lobby · Correspondence**.
  * Quick pairing: a 3×4 grid of tiles (≈ 280×165 px each): 1+0, 2+1 bullet; 3+0, 3+2, 5+0, 5+3 blitz;
    10+0, 10+5, 15+10 rapid; 30+0, 30+20 classical; "Custom". One click = start searching.
  * Lobby: a table (player · rating · time · mode rated/casual + variant icon), rows ≈ 45 px, a "— VARIANT —" divider
    between standard and variant seeks, a settings gear and a rating-graph toggle.
  * Correspondence: the same table with days per move; a "Create a game" button under it.
* **Right (≈ 420 px):** three large buttons stacked (≈ 420×67 px): **Create a game · Challenge a friend · Play with
  the computer**. At the bottom: "N players" / "N games in play" counters.
* **Below the fold (second row, same three columns):** Donate card · news timeline (3 items) · merch card; then a
  live mini-board of a top game with both clocks · three blog cards with images · **Puzzle of the day** board
  ("White to play"); then footer links and an "Open tournaments" table (name, time left bar, duration, players).

#### 1.4 "Create a game" dialog

Modal ≈ 440 px wide. Variant dropdown (with a one-line description) → tabs Real time / Correspondence / Unlimited →
two sliders (minutes per side, increment) with numeric badges → a 2×5 row of preset chips → Casual / Rated toggle →
"Your rating: N (category)" → rating range filter (−500 / +500 sliders) → one primary button.

#### 1.5 Profile

* **Left column (≈ 270 px):** one row per rating category (UltraBullet, Bullet, Blitz, Rapid, Classical,
  Correspondence, then Puzzles, Puzzle Storm/Racer/Streak): icon, rating, recent change arrow, games count, rank.
  Unplayed categories are greyed.
* **Main block:** name + online dot; counters (tournament points, studies, forum posts, blog posts); actions
  (edit profile, watch, opening database, More ▾); **rating history chart** with ranges 1M / 3M / 6M / YTD / 1Y / ALL
  and a range slider; facts (member since, last seen, time played, TV time, clubs); promo links (coach comparison,
  insights).
* **Tabs:** Activity (a day-by-day timeline: "Played N bullet games, rating ±N", win/draw/loss chips) · Games (counters
  all / rated / wins / losses / draws / advanced search; rows with a mini-board, time control, players with rating
  change, result, opening and first moves).

#### 1.6 Tournaments

* **Arena list:** left sidebar (my tournaments, calendar, history, FAQ; best players with their trophy; upcoming
  official tournaments with dates) + main area: a **horizontal timeline** (hour columns, a "now" line, coloured bars per
  tournament by speed/category, players count on the bar) and a "Finished" list. "Create tournament" button top right.
* **Swiss list:** "Playing now" and "Starting soon" lists (icon, name, club, rounds, time control, start, players),
  then an explanation, an **Arena vs Swiss comparison table** and a FAQ.

#### 1.7 Players

Left submenu (best players, rating distribution, tournament winners, shields, online bots, FIDE players). Main: an
"Online now" column and a grid of **leader cards per category** (3 per row, 10 names each).

---

### 2. Chess.com

#### 2.1 Sidebar

A left sidebar instead of a header: **Play · Puzzles · Learn · Practice · Watch · Community · More · Premium**, then at
the bottom search, the player, and icons for friends, messages, notifications and settings. Each item opens a flyout:

| Item | Flyout |
|---|---|
| Play | Play online · Play bots · Play a coach; Stats · Tournaments · Variants · Game archive |
| Puzzles | Puzzles · Daily puzzle · Puzzle rush · Puzzle battle · Themed puzzles |
| Learn | Lessons · Play a coach · Openings |
| Practice | Courses · Analysis · Vision · Endgames · Drills · a partner training service |
| Watch | A live event · Events · Chess TV · Streamers · Playing now |
| Community | Friends · Clubs · Members · Coaches · Chess stars · Ratings · Leaderboards · Chess today · News · Articles · Blogs · Forums · your clubs |
| More | Collections · Master games · Chess terms · Rules · Game database · Vote chess · Solo chess · Computer championship · a kids' site · Useful links · Board vision · Merch · Gift |
| Settings | All settings · Customise the sidebar · Light mode · Collapse · Help · Log out |

#### 2.2 Play page

The board on the left, a panel on the right with **six large tiles, each with an icon and a one-line subtitle**: play online,
bots, play a coach, play a friend, tournaments, variants; below them game archive and leaderboard links. The new-game
panel has tabs New game / Games / Players, a time-control picker (last used, then three presets per category: bullet,
blitz, rapid, daily), a variants list and an online counter ("N playing, M games today").

#### 2.3 Bots, tournaments, archive, leaderboards

* **Bots:** grouped by level (beginner … master, adaptive) with portraits and counts; collecting rewards for wins.
* **Tournaments:** tabs current / schedule / watch / create; a table with time control, duration, status, players, "Join".
* **Game archive:** filters by kind (online, daily, bot, coach), sorting, a report per game.
* **Leaderboards:** one per mode, including puzzles, puzzle battle and lessons.


### 3. ChessTempo

*Pending: the owner's screenshot collage. Fill in sections 3.1–3.7 in the same shape as section 1.*

---

### 4. Regence (current `dev`)

#### 4.1 Header

52 px. Logo + wordmark, then flat links (no submenus): **Play · Puzzles · School · Tournaments · Trainers ·
Leaderboard · Chess legends ▾** (the only dropdown: 20+ champions with photos, then "Masters of the past").
Right: language switcher · search · notifications · "About" (scales icon) · report a problem (bug icon) ·
settings (guests only) · account / Log in.

#### 4.2 Account menu

Header card (avatar, rating, online) then **17 items**: Profile · Puzzles · My games from other sites (import) ·
School · Watch · Tools · Teams · Feed · Messages · Shared analysis (study) · Tournaments · Leaderboard · Settings ·
Report a problem · Log out · Log out on all devices (+ Moderation for moderators). Footer: ping / server.

Four of them (Puzzles, School, Tournaments, Leaderboard) duplicate the header; **Watch, Tools, Teams, Feed,
Messages, Study, Import are reachable only from here.**

#### 4.3 Pages reachable only from inside other pages

| Page | Route | Linked from |
|---|---|---|
| Arenas | `/arenas` | Tournaments page card |
| Conferences | `/conferences` | Arena pages |
| Time machine | `/time-machine` | Tournaments page card, masters |
| Game library | `/library` | Watch page |
| Daily workout | `/workout` | Trainers page |
| Training programmes | `/programs` | Trainers page |
| Diagnostic exam | `/exam` | Trainers page, skill map |
| Opening repertoire | `/repertoire` | Trainers page, workout |
| Chess960 | `/play/960` | Trainers page, game viewer |
| Coaches' games | `/train/games` | Trainers page |
| Guess the move | `/guess` | School page, game viewer |
| Community rules | `/rules` | Sign-up dialog |
| Transparency | `/transparency` | About page |

#### 4.4 Section pages (what is inside)

| Section | Contents |
|---|---|
| Puzzles | Solve: by rating · of the day · timed (3 or 5 min, three mistakes). Train: themes · drills · defence · save the game. Your games: my mistakes. Side card: puzzle rating, solved, streak, theme filter |
| School | The big course · Chess basics · Mating patterns · Endgame trainer · Master games explained · Guess the master's move · Opening explorer · lesson lists by topic |
| Trainers | Daily workout · Programmes · Diagnostic exam · Repertoire · Chess960 · Coaches' games · board-vision mini-trainers |
| Tournaments | Arenas card · Time machine card · My tournaments · Legends of the week · New tournament form (format, size, time, 40+ opponents as chips) |
| Watch | Game of the day · Game library · tabs Live / Master archive / Collections |
| Tools | Board and explorer · Position editor · Import FEN / PGN · find mate |
| Leaderboard | One table, tabs Bullet / Blitz / Rapid / Classical |

#### 4.5 Home page

* **Guest:** an empty page with one card "Login required — please log in at the top right". No lobby, no board, no
  way to try anything.
* **Signed in:** the game hall. Three columns **≈ 23% / 45% / 22%** (435 / 860 / 414 px) — practically the same
  proportions as Lichess:
  * Left: hall header (session score, sound, flip) · **New game** button (opens a 3-step wizard: Opponent → Time →
    Start) · current tournament strip · tabs Lobby challenges / Playing now. With an empty lobby the column is a
    message in the middle of ~800 px of empty space.
  * Centre: the board (≈ 836 px square) with player bars and clocks.
  * Right: move list with tabs Moves / Coach / X-ray, blindfold setting, piece-set picker, navigation, FEN field,
    undo / reset.
  * Nothing below the fold.

#### 4.6 Profile (fresh player)

Left column ≈ 345 px with avatar, name, member since (mostly empty). Main: **Achievements grid first** (≈ 760 px of
height), then posts, then rating tiles (4 categories) and games / win rate / W-D-L.

---

### 5. Cross-map

How each function is reached. "Header" = one click from any page; "Account" = in the account menu; "Inside" = only via
another page; "—" = not found in the code.

| Function | Lichess | Regence | Note |
|---|---|---|---|
| Quick pairing by time control | Home centre, 1 click | Wizard, 3 steps | |
| Lobby of open challenges | Home centre tab | Hall left column tab | |
| Play the computer | Home right button | Wizard step 1 | our bots are a key feature |
| Challenge a friend | Home right button | Wizard (person → link) | |
| Correspondence | Home tab | — | |
| Arenas | Play ▸ | Inside (Tournaments) | |
| Swiss | Play ▸ | Inside (Tournaments form) | |
| Simuls | Play ▸ | — | |
| Historical-field tournaments | — | Inside (Time machine) | ours only |
| Puzzles by rating | Puzzles ▸ | Header → Puzzles | |
| Puzzle themes | Puzzles ▸ | Puzzles page | |
| Puzzle of the day | Home, below fold | Puzzles page | not on our home |
| Timed puzzles | Puzzles ▸ Storm | Puzzles page "Timed" | |
| Puzzle streak / racer | Puzzles ▸ | — (streak counter only) | |
| Puzzle dashboard | Puzzles ▸ | Side card (rating, solved, streak) | |
| Basics / lessons | Learn ▸ | Header → School | |
| Coordinates | Learn ▸ | Trainers (board vision) | |
| Study (shared analysis) | Learn ▸ | Account | |
| Coaches directory | Learn ▸ | — | |
| Courses / programmes / exam / workout | — | Inside (Trainers) | ours only |
| Live games | Watch ▸ | Account → Watch | |
| TV / featured game | Watch ▸ + home mini-board | Watch "Game of the day" | not on our home |
| Broadcasts / streamers / videos | Watch ▸ | — | |
| Master archive / library | Tools ▸ explorer (masters db) | Inside (Watch) + Legends ▾ | ours richer |
| Players / leaders | Community ▸ | Header → Leaderboard (one category at a time) | |
| Online now | Community ▸ Players | — | |
| Friends | Community ▸ + header icon | Search + profile follow | |
| Teams / clubs | Community ▸ | Account | |
| Forum / blog | Community ▸ | Account → Feed | |
| Messages | Account | Account | |
| Analysis board | Tools ▸ | Account → Tools | |
| Opening explorer | Tools ▸ | Tools, School | |
| Board editor | Tools ▸ | Tools "Position editor" | |
| Import game | Tools ▸ | Account + Tools | |
| Advanced game search | Tools ▸ + profile | — | |
| Settings | Account | Account / header (guest) | |
| Appearance quick switch | Account submenus | Settings page + board picker | |
| Online players / games counters | Home right | — | |
| Report a problem | Footer | Header + account | |

---

### 6. Observations (for discussion, not decisions)

1. **Grouping.** Lichess: six menus of 4–6 items each, account menu of 4. Ours: seven flat links + one dropdown,
   account menu of 17, and 13 pages reachable only from inside other pages. Several of our strongest features
   (bots, time machine, programmes, repertoire, library) are two or three clicks deep.
2. **Guest home.** Lichess lets a visitor see the lobby and start playing; ours shows an empty "Login required" card.
3. **Time to first move.** Lichess: one click on a tile. Ours: New game → Opponent → Time → Start.
4. **Proportions are already fine** (≈ 23 / 45 / 22 vs ≈ 22 / 45 / 22). The difference is content: Lichess fills the
   side columns with actions and live signals; our left column is mostly empty when the lobby is empty, and nothing is
   below the fold.
5. **Profile order.** Lichess: ratings and their history first, activity second. Ours: achievements first, ratings at
   the bottom of the first screen.
6. **Tournaments page.** Lichess shows what is running and what starts soon, creation is a button. Ours is dominated by
   the creation form (40+ opponent chips, each with a repeated "(meas.)" label).
7. **Things only we have** and that deserve a visible place: historical bots and legends, time machine, the big course,
   programmes / workout / exam, repertoire, game library, coach and X-ray on the board.

### 6a. Owner decisions (28.11.2026)

1. **Header model: grouped dropdowns**, like Lichess (top bar; a sidebar like Chess.com is not needed: our page layout
   is already Lichess-like). Done in `components/nav/MainNav.tsx` + `navGroups.ts`:
   * **Play** — new game · tournaments · arenas · time machine · masters of the past · Chess960;
   * **Puzzles** — by rating · of the day · timed · themes · defence · save the game · my mistakes (signed in);
   * **School** — the big course · basics · mating patterns · endgame trainer · master games explained · guess the move · all of the school;
   * **Trainers** — daily workout · programmes · diagnostic exam · repertoire · coaches' games · all trainers;
   * **Watch** — live games · game library;
   * **Community** — leaderboard · conferences · teams · feed · messages (signed in, not in kid mode);
   * **Tools** — analysis board · games from other sites · shared analysis (signed in);
   * **Chess legends** — the champions with portraits and the masters of the past (unchanged).
   The account menu keeps only the account (profile, messages, moderation, settings, report a problem, log out). Below
   `md` a "Menu" button opens a panel with all groups. Group buttons carry no arrow, like Lichess: seven arrows would push
   the labels off a laptop screen.
2. **Guests may play bots and solve puzzles without an account** — the guest home and puzzles follow in a separate change.

### 7. Open questions for the owner

1. May a guest play a bot (or solve a puzzle) without an account? (Decides what the guest home can offer.)
2. Header model: grouped dropdowns like Lichess, or keep flat links and only move items out of the account menu?
3. Is the game hall (board in the centre) the home page, or should the home page be a hub and the board open on demand?
4. Which of the missing functions are wanted at all: correspondence, simuls, streak/racer-style modes, online counters,
   advanced game search, coaches directory, broadcasts?

Revisit sections 5–7 once Chess.com and ChessTempo are added.

---

<!-- Was docs/research/chess-data-model.md until 03.12.2026 -->
## Chess data: how games, positions and players are stored (task 29.2)

Written 28.11.2026 after the schema audit (`docs/RESEARCH.md#database-audit-task-291-2026-11-17`, finding 2 "Four representations of a game").
It records what is decided, why, and what to do as the database grows.

### 1. Where a game lives

| Table | What | Moves are stored as | Why it is separate |
|---|---|---|---|
| `games` | own games against people and bots, tournament games, the masters' archive | a PGN string (`pgn`), the start position in `initial_fen` or the PGN `FEN` header, the review in `analysis_json` | references players (`users`), carries ratings, clocks, fair-play telemetry and the game's live state |
| `library_games` | the library (books, collections, up to millions of games) | UCI moves separated by spaces (`moves`) plus `start_fen`; duplicates are recognised by `moves_hash` | compact for a mass import; players are names, not accounts |
| `imported_games` | games from lichess, chess.com and PGN files, one copy per player | a PGN string and the review | belongs to one player (`user_id`), keyed by the source's id |
| `moves` | not a game representation: the anti-cheat telemetry buffer (pre-move, latency, rhythm, focus) | one row per move | raw rows older than 90 days are deleted after the summary goes to `games.telemetry_summary` (`telemetry_retention.py`) |

**Decision:** the three game tables stay apart (they differ in owners, keys and size), and code reads a game through one
interface instead of parsing each table its own way. That interface is `src/services/game_record.py`: `GameRecord`
(source, id, names, result, ECO, event, date, start FEN, chess960, main line in UCI, PGN, review) built by `from_game`,
`from_library`, `from_imported`. Personal puzzles (own and imported games through one path), repertoire deviations and
the "guess the move" caption read it; a new reader of game moves takes a `GameRecord` too.

A single merged table was rejected: the library would carry empty player references and clocks for millions of rows,
and imported games would mix with the games that ratings and fair play are computed from.

### 2. PGN string or separate tables

- **The game itself** is one string: PGN (`games`, `imported_games`) or UCI (`library_games`). A game is always read and
  written whole, so a row per move would only multiply the rows by about 80.
- **Positions for search** are separate tables: `position_stats` (move statistics per position hash) and
  `position_games` (which game passed through a position), built by `position_index.py`. Searching "games through this
  position" needs an index, not a PGN scan.
- **The review** is JSON text (`analysis_json`). It becomes `JSONB` only when a query searches inside it (for example,
  "games with a blunder on move 20"), as the audit notes.

### 3. Archive players

The 4,529 masters of the past and their opponents are rows of `users`. They used to be recognised by comparing the
password field with a marker string copied into three modules. Now (migration `b5e2c8f1a7d3`) they have the explicit
flag `users.is_archive`, set from that marker. A `CHECK` keeps the flag only on non-playing (`is_bot`) rows. The rules
"live player", "ranked player" and "archive game" live in one module, `src/services/player_kinds.py`, and the seed
creates archive players through `player_kinds.archive_player`.

**Why not a separate `archive_players` table:** archive games are ordinary `games` rows with two player references, and
the game viewer, the opening explorer, "Watch", the position index and the champions' pages read them like any game.
A separate table would need a second, nullable pair of references in `games` (or a polymorphic reference) and a branch
in each of those readers. That is a large change for 4.5 thousand rows. The cost the audit named, rankings having to
skip these rows, is covered by four partial indexes `ix_users_ranked_{bullet,blitz,rapid,classical}` over ranked
players only: the leaderboard reads the top of the index instead of sorting the whole table.

### 4. Growth plan

The numbers are thresholds to act on, not forecasts. Check them on the production server
(`SELECT relname, n_live_tup, pg_size_pretty(pg_total_relation_size(relid)) FROM pg_stat_user_tables ORDER BY 3 DESC`).

| Table | Grows with | Action, and when |
|---|---|---|
| `position_games` | every indexed game times its plies (the largest table, 65% of the audited database) | at ~100 million rows: partition by hash of `position_hash` (8-16 parts); the lookups always give the hash |
| `games` | games played and the archive | at ~10 million rows or 50 GB: partition by `finished_at` (yearly), keeping games in progress in the current part; old reviews (`analysis_json`) can move to object storage and be loaded on demand |
| `moves` | moves of games of the last 90 days | already bounded by `archive_move_telemetry`; no partitioning needed |
| `library_games` | imports by the owner | no action below ~10 million rows; the indexes are on the filtered columns |
| `imported_games` | players' imports | bounded per import and by the import rate limit (`GAME_IMPORT_*`, `RATE_LIMIT_GAME_IMPORT*`); deleted with the account (`ON DELETE CASCADE`) |
| `users` | registrations | the partial indexes above keep rankings off bot and archive rows |

Partitioning needs a migration written by hand (Alembic does not generate it). Do it on a copy restored from a snapshot
first (section 5).

### 5. Restore from a snapshot: the drill of 28.11.2026

Snapshots are made by the `backup` service (`scripts/backup/pg_backup.sh`, `pg_dump -Fc`), and every
`BACKUP_VERIFY_EVERY_DAYS` days it restores the latest snapshot into a throwaway side server (DEPLOY.md, section 5). The drill
checked more than that automatic check does. It took a fresh snapshot of the local database, restored it into an empty
database and compared the row count of every table with the live database.

| | Result |
|---|---|
| `pg_backup.sh once` + `verify` | snapshot 7.9 MB, verified: revision `f7b3d9e1a5c2`, users 4,530, games 27,597 |
| Full comparison | 62 tables, 0 differ |
| Restore time | about 1 s (database 52 MB; the local copy has no position index and no library) |
| Restored revision | `f7b3d9e1a5c2`, the head before this task's migration |

The local database is small. Repeat the drill on the production server after the archive, the library and the
position index are loaded, and record the restore time: it is the real recovery time after a disaster.

---

<!-- Was docs/db-audit-2026-11-17.md until 03.12.2026 -->
## Database audit (task 29.1), 2026-11-17

A report for the owner: what is fine in the schema, what to fix and in what order. The facts were collected by a script from the models
(`src/models/`) and from the local development database (PostgreSQL 16.15, 43 tables, 278 MB). Volumes on the production server
will differ, but the conclusions about the structure do not depend on them.

### In brief

The schema is in good shape: there are no discrepancies between the models and the database, natural keys are protected, and the main queries
use indexes. No gross errors that could lose or corrupt data were found. Six
redundant indexes (fixed in this same PR), one slow lookup (fixed) and several data-design decisions that
are better made before growth were found — they are described below and need your choice.

### What is fine

- **Models and database match.** `alembic check` finds no differences; all 57 migrations apply up to the head.
- **Time.** All 61 time columns are timezone-aware (`timestamptz`); there are no naive ones.
- **Natural keys are protected.** 27 uniqueness constraints: a participant's place in a tournament, the "follower —
  player" pair, a puzzle from a source, a repertoire move, a player's achievement, a game in a collection and so on. Where a key
  is composite by meaning (puzzle theme, theme progress, exercise record), it is the primary key.
- **Deletion of related data is well thought out.** Of 58 foreign keys, 43 are `CASCADE` and 10 are `SET NULL`; there is not a single
  `SET NULL` on a required column.
- **The main queries use indexes:** a player's game archive, position lookup in the opening reference, notifications,
  puzzle attempts, games of a collection.
- **No orphans:** no themes without puzzles, positions without games, or games without players were found in the database.

### Fixed in this PR

1. **Six redundant indexes: the database shrank from 278.3 to 249.9 MB.** Four duplicated the primary key (`ix_games_id`, `ix_users_id`,
   `ix_moves_id`, `ix_bot_personalities_id`), two duplicated the start of the unique index in the position index
   (`ix_position_games_position_hash` — 15.9 MB, `ix_position_stats_position_hash` — 11.1 MB). Each redundant
   index slows down writes and takes up memory; after removal the queries go through the primary key and the unique
   index; plans were captured before and after, the cost is the same.
2. **Case-insensitive player lookup by name.** Profile, registration, player search and reports look up by
   `lower(username)`, and there was no index for that expression — every query read the whole players table. Added
   the index `ix_users_username_lower`: the estimated query cost dropped from 355 to 77.

### Findings awaiting your decision

#### 1. The position index is 65% of the database (priority: medium, before growth)

`position_games` and `position_stats` take 180 MB of 278 with 27.6 thousand games: there are 30 rows per game.
At 1 million games that is about 6.5 GB and 30 million rows.

- Both tables have a surrogate primary key `id` that nobody uses (0 accesses) — another 27 MB. Make the pair
  (`position_hash`, `game_id`) and (`position_hash`, `move_uci`) the primary key: this is a key change, a separate
  migration.
- Decide which games to index: currently all finished ones, the first 30 plies. For the opening reference,
  games of weak players and blitz can be left out.
- As it grows — partition `position_games` by hash.

#### 2. Four representations of a game (priority: medium, this is task 29.2)

A game is stored in four places with different fields: `games` (own games, the masters' archive, tournament simulations),
`library_games` (the library), `imported_games` (from other sites), plus `moves` — a moves table that is almost
empty: 75 rows for 4 games out of 27,627; the moves actually live in the PGN.

- Decide the fate of `moves`: either delete it (moves are in the PGN, analysis in `analysis_json`), or always populate it.
  A half-way state is worse than either option.
- Archive players (4,531 records) live in `users` together with real accounts: they have no `username_key`, and every
  "real players" query has to filter them out. Move them to a separate `archive_players` table, or at least
  add a partial index over real players.

#### 3. Enumeration values without a database check (priority: low)

24 columns store one of several values as a string (`tournaments.status`, `reports.kind`, `feedback.status`,
game results), and there is one `CHECK` constraint in the database for the whole schema. Currently correctness rests on the code. An error in the
code or a manual edit can write a nonexistent status. Adding `CHECK` on statuses and results is a mechanical
migration that does not change behavior.

#### 4. Foreign keys without an index (priority: low)

14 reference columns without an index. While the tables are small, this is not noticeable. As they grow, deleting a player will read
`arena_games` in full (two columns with `CASCADE`), `games.winner_id`, `moves.player_id`. Add indexes wherever a reference
takes part in a cascade or a selection.

#### 5. Deleting a player and their games (priority: low, verify the intent)

`games.white_player_id`, `games.black_player_id`, `games.winner_id`, `moves.game_id` and `moves.player_id` have no
delete rule set: the database will not let you delete a player who has games. Currently this does not get in the way, because an account is anonymized
rather than deleted. It is worth recording this as a decision right in the models (`RESTRICT`), so that it does not look like an omission.

#### 6. JSON in text columns (priority: low)

`games.analysis_json`, `imported_games.analysis_json`, `bot_personalities.config_json`,
`tournament_players.config_json` are text; elsewhere the `JSON` type is used, nowhere `JSONB`. As long as nobody searches by contents,
there is no difference. If queries over the analysis are needed (for example, "games with a blunder on move 20"), switch to
`JSONB`.

#### 7. Indexes that are not used (priority: low, re-check on production data)

`ix_games_eco`, `ix_games_site`, `ix_users_is_cheater` — 0 accesses in the local statistics. The local database is not
representative: decide from the production server's statistics a month after launch.

### What was not checked

- Load: the plans were captured on local volumes. At a million games some of the plans will change — re-check after
  the archive is loaded onto the server.
- Backups and restore: the `backup` service exists, but a restore check was not part of this audit
  (recorded in 29.2).
- Redis: the state of games in progress and of queues is a separate topic and is not part of the schema audit.

### Done by the owner's decision (18.11)

Finding 1, first part — migration `c9a4e7d2f5b8` (`chore/position-index-keys`): `position_stats` has the primary key
(`position_hash`, `move_uci`), `position_games` has (`position_hash`, `game_id`); the surrogate `id` columns and the unique indexes that
duplicated them were removed. Not done: selection of the games to index (weak players, blitz) and partitioning — to be decided from
the production server's statistics.

Findings 3–5 were closed by migration `59c61fc287c2` (`chore/db-integrity`):

- **Indexes** on all 15 references without an index (`invites.created_by` and
  `hidden_conversations.other_id` were added to the 14 from the report; `games.winner_id` and `moves.player_id` are among them).
- **Explicit `RESTRICT`** on `games.white_player_id / black_player_id / winner_id` and `moves.game_id / player_id`.
- **`CHECK` on 20 enumeration columns.** The value sets are tuples in the models (`src/models/base.one_of`); their
  agreement with the service checks is verified by `tests/test_db_integrity.py`. The migration first looks for invalid
  values and stops with a list of them; the local data passed the check.
- **Deliberately without `CHECK`:**
  - `games.status` — already a dedicated PostgreSQL enum type;
  - ~~`games.result` and `imported_games.result`~~ — closed by migration `f2a7c4e9b1d6`: the result of a foreign PGN is normalized
    by `game_engine.normalize_result` (import, library, archive loader), the stored strings were normalized, and the `CHECK`
    was added;
  - `puzzles.source`, `defense_drills.source`, `notifications.kind`, `product_events.kind`,
    `tournaments.career_stage`, `games.termination` — registries that grow with data.

### Proposed order

1. A decision on the `moves` table and on archive players in `users` (finding 2) — the rest depends on it.
2. Composite primary keys in the position index (finding 1).
3. `CHECK` on enumerations and indexes on foreign keys (findings 3 and 4) — in one migration.
4. The rest — by the production server's statistics.

## How people spend their clock in bullet, blitz and rapid (task 39.134)

**Why.** The owner (23.12.2026): in a 3+2 game the bot "Adventurer" spent almost no time and ended 30-40 s up on its
start. The bot's pause (0.3-2.9 s, `calculate_authentic_thinking_time_ms`) did not know the clock, and in 3+2 every move
gave it 2 s back. The owner asked for data on how people spend their time in blitz and rapid, for the bots' "thinking"
to follow it, and for a bot's chance to lose on time to fall as its rating grows.

**Data.** The Lichess open database (CC0 1.0), `lichess_db_standard_rated_2026-11.pgn.zst`: the first 2.5 million games
of the dump, of which 2.23 million in the 11 time controls of Lichess's quick pairing (1+0 to 30+20). Two kinds of games
are left out:
- games lost on time by a player with more than 20% of the base left (83.4 thousand): these players left, they did not
  run out;
- games of BOT accounts (8.4 thousand): engines playing through the bot API, not people. With them the 2400+ band looked
  as if it ran out far less often (3+2: 5.5% instead of 8.3%).

Every timed move is a sample: the share of the remaining clock it took, by time control, the mover's rating band, the
number of the move and the clock left. `scripts/build_time_use.py` counts it into `src/services/bots/time_use.json`;
only counts and quantiles are kept.

**Games lost on time, by the loser's rating band (Lichess ratings; a dash: fewer than 200 games in the band):**

| Control | <1200 | 1200-1499 | 1500-1799 | 1800-2099 | 2100-2399 | 2400+ |
|---|---|---|---|---|---|---|
| 1+0 | 33.7% | 31.1% | 28.9% | 25.9% | 23.1% | 18.4% |
| 2+1 | 19.1% | 16.8% | 16.5% | 17.1% | 16.5% | 15.2% |
| 3+0 | 13.5% | 12.0% | 12.2% | 12.8% | 12.2% | 9.8% |
| 3+2 | 8.2% | 7.8% | 8.5% | 10.1% | 10.8% | 8.3% |
| 5+0 | 8.3% | 8.0% | 8.5% | 9.5% | 9.2% | 7.1% |
| 5+3 | 5.8% | 6.4% | 7.5% | 8.4% | 8.6% | — |
| 10+0 | 2.3% | 2.4% | 2.9% | 3.9% | 4.1% | 4.5% |
| 10+5 | 1.3% | 1.9% | 2.7% | 3.7% | 3.4% | — |
| 15+10 | 0.8% | 1.7% | 2.2% | 3.1% | 1.9% | — |

**Mean seconds per move, band 1500-1799, by the number of the move** (2-3, 4-6, 7-10, 11-15, 16-20, 21-25, 26-30, 31-40,
41-50, 51-60, 61-80, 81+):

| Control | Seconds |
|---|---|
| 3+0 | 1.2, 1.7, 2.6, 3.9, 4.7, 4.7, 4.3, 3.2, 2.0, 1.4, 1.1, 0.8 |
| 3+2 | 1.7, 2.6, 4.4, 6.5, 7.5, 7.3, 6.2, 4.6, 3.1, 2.4, 2.1, 1.9 |
| 10+0 | 2.8, 4.4, 6.9, 9.2, 10.6, 10.9, 10.2, 8.1, 5.5, 3.9, 3.0, 2.3 |
| 15+10 | 6.6, 12.1, 19.2, 25.3, 28.1, 26.4, 22.8, 17.6, 12.0, 9.5, 8.0, 8.2 |

**What people do:**
- The opening is quick, the time goes to the early middlegame (moves 16-25), the endgame is quick again.
- Nobody banks the increment. In 3+2 people end a game they did not lose on time with about half of the base left: 0.51 of it below 1200, 0.35 at 2100-2399, 0.30 at 2400+. Stronger players use more of their clock in every control.
- Running out is a matter of the last seconds. In 3+0, a player with less than 1.8 s left fails to make the move 41% of the time; with 4.5-9 s left, 1.7% of the time. In 3+2 the figures are 23% with 1.8-4.5 s left and 4% with 4.5-9 s left.
- The share of games lost on time clearly falls with rating only in bullet (1+0: 34% → 18%). In blitz the 2400+ band runs out somewhat less often than the 2100-2399 one. In 3+2, 5+3 and 10+0 the share grows from the weakest band to the 2100-2399 band, and in 10+0 on to 2400+.

**The model** (`src/services/bots/think_time.py`; the server names the pause and the client runs the bot's clock during it):
1. The game's control maps to the nearest of the 11 quick-pairing controls. Its base is the bot's own starting time, so a bot that gives a time handicap plays its shorter clock as a whole game. Under the "hourglass clock" handicap the bot keeps the short untimed pause.
2. The share of its clock the bot spends is drawn from the people's distribution for its rating band, move number and clock left. A forced move takes the bottom of the draw and a book move its lower half. Nothing else about the position moves the draw (task 39.139, "Sharp positions" below). A historical bot's own pace multiplies the share.
3. Before each move the bot may run out of time. The chance is the people's chance for that clock left, times `min(1, (1200 / rating)^3)`.
4. A stronger bot also keeps time in hand. The strength of this rule grows straight from nothing at 1200 (a bot as careless as people) to all of it at 2400:
   - it keeps a share of its base for the moves to come, up to 5% from 2400 on;
   - where the increment does not pay for a move (sudden death), it spreads its clock: one move takes at most 1 / (1 + 25 × strength) of it, so a long game shrinks the clock by a share rather than running it down to the shortest move.
5. A move takes at least 0.5 s, because the move request itself takes about that long: 0.35 s at the median and 0.5 s at the 95th percentile on production. A shorter pause would not bring the move sooner; it would only count clock the bot does not have.

The arena's house bots (`src/services/house_bots.py`, task 39.135) take their pause from the same rules, with their own rating and the clock they had on the server when their turn began. A book move is quicker there too. The pause is counted from the opponent's move, as a person's is: the time the runner takes to see the move and to choose one is part of the pause, not added to it. The runner looks at the bots' games every 0.25 s. It used to look every 2 s, and that alone cost a bot about 1.15 s a move on top of its pause: the whole increment of 2+1. When the rules say a house bot runs out, it makes no move and the server's clock ends the game. Its own first move it always makes, because a missing first move ends the game as a no-show, not as a loss on time.

**The owner's rule and the data.** The data supports "the stronger, the rarer" only at the edges, so the model applies the owner's rule explicitly (rules 3 and 4):
- A bot of 1200 or below runs out of time like people: the same chance at every clock left, no time kept in hand.
- Above 1200 its chance falls (at 2400 it is an eighth of theirs) and it keeps more time in hand (rule 4). Together they make its losses on time rarer gradually with the rating, faster than the factor of rule 3 alone.
- Without rule 4, people's pace alone brings a strong bot into time trouble as often as anyone, because its games are longer. In simulation the 2600 bot then ran out in 36% of 1+0 games, 13% of 3+0 and 6.5% of 10+0 games, more often than people of its band.
- The price: in sudden death a strong bot ends a game with more of its clock than strong people (3+0 at 2400: 0.48 of the base against 0.31). With an increment it ends like them (3+2: 0.28 against 0.30).

**Simulated games lost on time with the model**, bot (people of its band). It is computed as
`test_the_stronger_the_bot_the_rarer_its_loss_on_time` (`tests/test_bot_think_time.py`) computes it: 600 games per cell,
seed 23, free moves (30 legal, no book), each game as long as a game drawn from the people of the
bot's band in that control.

| Control | 1000 | 1400 | 1800 | 2200 | 2600 |
|---|---|---|---|---|---|
| 1+0 | 34.8% (33.7%) | 19.5% (31.1%) | 4.3% (25.9%) | 1.5% (23.1%) | 1.2% (18.3%) |
| 2+1 | 17.7% (19.1%) | 15.0% (16.8%) | 6.2% (17.1%) | 0.7% (16.5%) | 1.2% (15.2%) |
| 3+0 | 13.8% (13.5%) | 6.5% (12.0%) | 0.7% (12.8%) | 0.0% (12.2%) | 0.0% (9.8%) |
| 3+2 | 8.3% (8.2%) | 6.5% (7.8%) | 3.8% (10.1%) | 0.7% (10.8%) | 0.7% (8.3%) |
| 5+0 | 11.2% (8.3%) | 2.5% (8.0%) | 0.0% (9.5%) | 0.0% (9.2%) | 0.0% (7.1%) |
| 10+0 | 2.3% (2.3%) | 0.8% (2.4%) | 0.2% (3.9%) | 0.0% (4.1%) | 0.0% (4.5%) |

The weakest bot runs out about as often as people of its band. In 5+0 it runs out a little more often (11.2% against
8.3%): its shortest move is 0.5 s, the move request itself, while people in time trouble premove faster. With a 0.1 s
shortest move it would be 8.7%. A bot's book moves in the opening, left out here, save it a little more time.

The test holds the rule on these 6 controls:
- the weakest bot runs out most often, and the strongest at most a quarter as often;
- the two strongest (2200 and 2600) run out in at most 3% of games;
- the weakest runs out at most 4 points more often than people of its band, and at least a third as often where people
  run out in 5% of games or more; there the 1400 bot runs out at least a fifth as often as the weakest, so the fall is
  gradual.

**The limit of the shortest move.** A clock that cannot pay the reserve and 0.5 s pays 0.5 s a move, so in sudden death
a long enough game runs any clock out. In 1+0 the 2600 bot lasts a game of 60 own moves (it runs out in 0.3% of them),
but runs out in 62% of games of 80 own moves and in all games of 90. People of its band play more than 80 own moves in
0.6% of their 1+0 games. In 3+0 the 2600 bot's limit is about 120-140 own moves; people play games that long in 0.01% of their
games. `test_in_sudden_death_a_long_enough_game_runs_any_clock_out_at_the_shortest_move` names this limit. Lifting it
would mean charging the bot's clock for its thinking only, not for the request.

**Sharp positions (task 39.139).** The first model also moved the draw by the captures on offer: up by as much as 0.1
where more than two were on offer, down in a quiet position. The simulation above plays free moves with two, the
neutral number, so it never saw the rule act. In real play the rule made the bots slower than people:
- The share is steep at the top of its distribution, so a draw moved up gains more time than one moved down loses.
- A draw moved past the top quantile stays there. With six captures on offer, a move took the people's top share (their
  99.5th percentile, two thirds of the clock or more in a 3+2 middlegame) in 10.5% of moves instead of 0.5%.
- Over the positions of seeded random play, which keeps many captures on offer as a sharp middlegame does, the 1000 bot
  ran out of time in 48% of 1+0 games (people of its band: 33.7%), 29% of 3+0 games (13.5%) and 23% of 3+2 games (8.2%).
- On production, after the arena's house bots took the model (0.19.34, 23.12.2026), 5 of 9 arena games ended on time,
  against 1 of about 230 before.

The people's shares are of all their positions together, so the rule is gone: a position may make a move quicker (a
forced move, a book move) but never slower. Over the same positions the 1000 bot now runs out in 34.2% of 1+0 games,
13.7% of 3+0 games and 7.7% of 3+2 games. `test_over_the_positions_of_a_game_a_bot_runs_out_no_more_often_than_people`
checks this, and `test_nothing_in_a_position_makes_a_bot_think_longer_than_the_people_draw` guards the class. A bot that
thinks longer in sharp positions would need the people's data split by the captures on offer, with their total time kept.

## Lichess open databases: what we import and how (task 54.1)

Owner decision of 27.12.2026 (`docs/owner-decisions/README.md`, section 26): import every large open database of
Lichess. This section is the plan of task 54.1: what each dump is, what it costs to hold, what fits the current server
and in which order the tasks 54.2-54.8 go. Figures were read on 27.12.2026 from https://database.lichess.org (plain
HTTP requests; the files answer `200` to a normal client) and measured on this repository.

**Licence.** The site states: "Database exports are released under the Creative Commons CC0 license". Broadcast games
are the exception: CC BY-SA 4.0 (task 54.5 checks that showing them is compatible with the project licence first).

### The dumps

| Dump | Size (compressed) | Content | Updated |
|---|---:|---|---|
| Standard rated games | 2.67 TB in 167 monthly `.pgn.zst` files; November 2026 alone is 30.9 GB | 8,410,854,903 games (≈95 million a month now) | monthly |
| Chess960 games | 10 GB, 160 files | 30,553,404 games | monthly |
| Seven other variants | 0.8-7.9 GB each, ≈26 GB together | 135 million games together | monthly |
| Broadcast games | 790 MB, 83 files | 1,335,880 games (CC BY-SA 4.0) | monthly |
| Puzzles | 311 MB (`lichess_db_puzzle.csv.zst`) | 6,217,718 puzzles, rated and tagged | 24.12.2026 |
| Position evaluations | 22.6 GB (`lichess_db_eval.jsonl.zst`) | 418,731,891 positions, several PVs each | 02.12.2026 |
| Opening names | GitHub `lichess-org/chess-openings` | ECO codes and names | already imported (`src/services/data/openings.tsv`, 15.11.2026) |

### The server (27.12.2026)

150 GB disk, 76 GB free; 8 GB RAM; 4 vCPU shared with the live site. Owner decision of 16.12: no outside storage until
the project is funded. So a stage that does not fit runs on bought capacity only after the owner's yes.

### What fits and how

| Task | Plan | Fits now? | Estimate |
|---|---|---|---|
| 54.2 puzzles | Stream the `.zst` with the standard library (`compression.zstd`, Python 3.14), keep good-quality puzzles (the `acceptable` filter of `scripts/dev/build_puzzle_subset.py` and stricter), tag them with the existing `themes_for_row`, insert through `import_rows` in batches with a per-batch existence check (no set of millions of ids in memory) | **Yes** | ≈2 GB in PostgreSQL. Tagging costs 4.3 ms a puzzle (measured on 400 puzzles of the subset), so ≈7 CPU hours for all 6.2 million: a resumable one-off job at the lowest priority, one core, never at deploy time |
| 54.3 evaluations | Keep one line per position: a 64-bit position key plus a 32-bit check, the best move and its evaluation, depth - 16 bytes; a sorted file read through `mmap` with binary search, built offline from the stream | **Yes** | ≈6.7 GB for all 419 million positions (a PostgreSQL table would take ≈25-60 GB with row headers and an index). Lookups cost microseconds and no engine time; the fair-play guard covers them like any evaluation |
| 54.4 opening names | Already imported; refresh from the repository and add the Ukrainian names | Yes | negligible |
| 54.5 broadcasts | Into the library as their own source with the licence shown on each game | Yes, after the licence check | ≈3-4 GB |
| 54.6 standard games | Never stored raw: stream each monthly file and aggregate "position → moves, counts, results" by rating band and speed, up to a fixed ply, dropping rare positions | One month - yes; all 167 months - no | Measured 27.12 (below, "What people play: one month measured"): ≈615 games a second per core, ≈3,800 core-hours for all 8.4 billion games; ≈430 bytes a game unpruned, ≈18 bytes a game pruned at 5 games, still growing in proportion |
| 54.7 Chess960 games | The same aggregator per start position | Yes | ≈10 GB to stream, small aggregate |
| other variants | Only if variants are ever built (the "long drawer") | — | — |

### Stages and the owner's decision

1. **Now, on the current server, no cost:** puzzles (54.2), evaluations as a compact file (54.3), opening names
   (54.4), Chess960 statistics (54.7), one month of standard games to measure the aggregate (54.6, stage 1).
2. **Needs the owner's yes:** the aggregate of all 8.4 billion games (54.6, stage 2). The cheapest way is not a bigger
   server for good: rent an hourly cloud machine for the few days of computing (a Hetzner CCX33, 8 vCPU / 32 GB,
   ≈$0.22 an hour by third-party price checks of July 2026 - about $25-35 for ≈5 days) and bring back only the
   aggregate; if the aggregate does not fit the 76 GB free, a Hetzner volume (≈€0.057 per GB a month after the June
   2026 price change - ≈€11 a month for 200 GB). Prices are approximate and are checked on Hetzner's own page before
   ordering.
3. **Monthly refresh** (54.8) of every imported dump: a scheduled low-priority job with checksum checks.

### What people play: one month measured (task 54.6, stage 1, 27.12.2026)

`scripts/measure_people_stats.py` streamed the head of `lichess_db_standard_rated_2026-11.pgn.zst` (the November 2026
dump, ≈95 million games) through `src/services/people_stats.py`: each counted game adds one count per (position, move)
of its first 30 plies, split by 4 rating bands and 4 speeds, with the results. About 1% of games do not count (BOT
accounts, abandoned games, no clock). Measured on the development machine with 6 worker processes, keeping 1 position
in 16 by key and scaling the totals. On 25 thousand games the sample was within 0.5% of the full count.

| Games | Speed, games/s | Positions (all) | Cap 30 plies, all moves | Cap 30, moves seen ≥ 5 times | ≥ 10 | ≥ 50 | Cap 16, ≥ 5 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 101,728 | 2,439 | 2.0 M | 51 MB | 1.8 MB | 1.1 MB | 0.3 MB | 1.8 MB |
| 506,168 | 3,271 | 9.1 M | 236 MB | 9.1 MB | 5.0 MB | 1.3 MB | 9.0 MB |
| 1,000,125 | 3,451 | 17.2 M | 450 MB | 18.3 MB | 10.2 MB | 2.5 MB | 17.7 MB |
| 1,985,098 | 3,690 | 32.7 M | 862 MB | 36.4 MB | 20.2 MB | 5.0 MB | 34.4 MB |

The sizes are those of a compact file: an 8-byte position key and a 2-byte move per kept move, plus 13 bytes per
non-empty (band, speed) cell (`people_stats.EDGE_BYTES`, `CELL_BYTES`).

What it shows:
- **Speed.** About 615 games a second per core with python-chess. That is four times slower than the earlier estimate
  above ("a few thousand a second per core"). One month is ≈43 core-hours. All 8.4 billion games are ≈3,800 core-hours:
  about 5 days on a rented 32-vCPU machine, not on an 8-vCPU one. The rental figure in section 27 of the decisions
  needs this correction before the owner decides.
- **Size.** Unpruned, the aggregate grows by ≈430 bytes per game: ≈41 GB for one month. Even pruned at a fixed
  threshold it still grows in proportion to the games: from 0.5 to 2 million games, every pruned column grew ×4. So
  the long tail of moves seen a few times keeps widening at this scale. A month pruned at ≥ 5 is roughly 1.7 GB if the
  growth stays linear. For all games the threshold has to rise with the volume, or the depth has to fall: depth matters
  little once rare moves are dropped (cap 16 against cap 30 at ≥ 5: 34 against 36 MB).
- **Memory.** Counting in a Python dictionary needs ≈100 bytes per cell, and 2 million games already hold 39 million
  cells (≈4 GB unsampled). A whole month cannot be counted in memory on the 8 GB server. A month needs either a
  disk-based count (sorted runs merged at the end, dropping rare moves at the merge) or a two-pass count (find the
  moves seen often enough on a sample, then count only those).

**The disk-based count (27.12.2026).** `src/services/people_stats_store.py` with `scripts/measure_people_stats.py
--build FILE`: the counts go to sorted runs of 24-byte records every `--run-cells` cells, and the runs are merged at
the end. Equal cells are summed, and moves seen in fewer than `--min-games` games are dropped only after the sum. Over
128 runs are merged in groups first. Memory stays at about `--run-cells` × 100 bytes, whatever the month.

Checked on the first 500 thousand games, with 2 million cells a run and moves kept at 5 games or more:
- the result matched the sampled measurement within 0.5%: 65,293 positions, 117,482 moves, 608,738 cells, 14.6 MB;
- counting took 148 s on 6 cores and 6 runs (272 MB);
- the merge took 15 s.

A whole month at that rate:
- ≈52 GB of runs (≈545 bytes a game), which fits the 76 GB free;
- ≈50 minutes of merging;
- ≈43 core-hours of counting.

On the server it runs at the lowest priority, one core, in about two days. The run files are deleted after the merge.

Next step of 54.6 (stage 1 continued, no cost): run `--build` over one whole month at the lowest priority (the owner
starts it, as with the puzzle load), then choose the depth and threshold from the result. Stage 2 stays with the owner.

### Chess960: one whole month measured (task 54.7, 27.12.2026)

The same count over the whole `lichess_db_chess960_rated_2026-11.pgn.zst` (125 MB) with `--variant chess960`. Each
game starts from its FEN header, and all start positions share one table. 1 position in 4 was kept by key.

| Games | Skipped | Speed, games/s | Cap 30, all moves | Cap 30, moves seen ≥ 5 times | ≥ 10 | ≥ 50 |
|---:|---:|---:|---:|---:|---:|---:|
| 101,662 | 3,496 | 2,141 | 64 MB | 0.8 MB | 0.4 MB | < 0.1 MB |
| 202,789 | 7,203 | 2,566 | 126 MB | 1.8 MB | 0.9 MB | 0.1 MB |
| 354,492 (the month) | 13,294 | 2,945 | 217 MB | 3.4 MB | 1.7 MB | 0.3 MB |

What it shows:
- A month takes 2 minutes on 6 cores. All 30.6 million games of the dump are ≈86 such months: about 3 hours on 6 cores
  or ≈17 core-hours, which the current server can do at the lowest priority.
- About 3.6% of games do not count, mostly BOT accounts.
- Every start position occurs within a month: about 370 games each. So below the first few plies the games spread
  out, and pruning keeps few positions (21 thousand at ≥ 5 in a month).
- Unpruned, the whole dump would be ≈19 GB. Pruned at ≥ 5 it would be at most ≈300 MB if the growth stays
  proportional (it can only be less: repeated starts make it sublinear). That fits the server.
- A month counted in memory unsampled is ≈10 million cells, about 1 GB, so it fits on its own. Merging all the months
  still needs the disk-based count of 54.6, because moves seen a few times in each month add up to frequent ones.

### Both whole counts done (tasks 54.6 and 54.7, 29.12.2026)

Both counts ran on the development machine with `--build`, 6 worker processes and `--min-games 5`. The run files were
deleted after the merges.

| | Standard, November 2026 (54.6) | Chess960, all months 2013-08..2026-11 (54.7) |
|---|---:|---:|
| Games counted | 93,907,669 | 29,167,924 |
| Games skipped (BOT accounts, abandoned, no clock) | 1,238,724 (1.3%) | 544,471 (1.8%) |
| Counting | 41,846 s (11.6 h), 508 runs | 25,666 s (7.1 h), 197 runs |
| Run files at their peak | 49.4 GB (≈526 bytes a game) | 19.3 GB |
| Merge | 4,908 s (82 min) | 2,525 s (42 min) |
| Positions / moves / cells kept at ≥ 5 | 13.1 M / 23.4 M / 115.4 M | 2.80 M / 5.67 M / 25.0 M |
| File | 2.77 GB | 0.60 GB |

Both files are bigger than the linear estimates above: 1.7 GB for the month and at most 300 MB for chess960. The tail
of moves seen a few times keeps widening with the volume, as the 2-million-game sample suggested.

A higher threshold needs no recount: the records are sorted by position and move, so each move's total is known from the
merged file, and a filter pass can drop the moves below the new threshold. Here is what each threshold keeps, read from
the two files:

| Threshold | Standard: positions | Standard: file | Chess960: positions | Chess960: file |
|---:|---:|---:|---:|---:|
| ≥ 5 | 13,133,582 | 2.77 GB | 2,799,919 | 0.60 GB |
| ≥ 10 | 5,625,891 | 1.60 GB | 1,131,478 | 0.33 GB |
| ≥ 20 | 2,610,474 | 0.91 GB | 493,189 | 0.18 GB |
| ≥ 50 | 991,396 | 0.41 GB | 172,141 | 0.08 GB |
| ≥ 100 | 483,888 | 0.22 GB | 77,527 | 0.04 GB |

The site reads a file through a read-only mmap and touches only the pages of the positions asked for, so the size costs
disk, not memory. Both files at ≥ 5 take 3.4 GB of the server's ≈48 GB free. That leaves room for the 54.3 rebuild,
which peaks at ≈35 GB. Recommendation: keep ≥ 5 as built. The rarest moves shown are still seen in 5 games, and a
higher threshold is a filter pass whenever disk gets tight.

## Sign-in with Lichess: mini-spec (task 55.1)

The owner's condition (27.12.2026): add it if it brings players; task 55.4 measures that. This mini-spec (STANDARD.md,
Appendix C.2) comes before the code of task 55.2. It reuses the Google sign-in (`src/services/google_oauth.py`, task
23.4) wherever the two flows are the same, so both follow one set of rules.

**Task / goal.** A person with a lichess.org account gets a Regence account, or signs in to theirs, without a new
password. One Lichess account maps to at most one Regence account.

**Out of scope.**
- Reading anything from Lichess beyond who the person is. Importing their games after the first sign-in is task 55.3.
  It uses the public games API by user name, so it needs no token.
- Lichess's own marks: their kid mode, closed accounts and fair-play flags. Regence's own rules (the `is_cheater`
  flag, ban evasion review) apply as for any account.
- Linking an existing account automatically by e-mail address. Lichess gives no address without the `email:read`
  scope, and we ask for no scope.

**Contracts.**
- Lichess side (documented at lichess.org/api, "OAuth"):
  - Authorization code flow with PKCE (S256) at `https://lichess.org/oauth`. `client_id` is any stable string of
    ours; nothing has to be registered. The scope is empty, which means identity only.
  - Token: `POST /api/token` with `grant_type`, `code`, `code_verifier`, `redirect_uri` and `client_id`. The answer
    is `{token_type, access_token, expires_in}` (a token lasts about a year).
  - Identity: `GET /api/account` with the token, which gives `{id, username, ...}`. The `id` is the user name in
    lower case and never changes.
  - The token is revoked at once with `DELETE /api/token`: nothing is kept. The access token is never written to
    the database, Redis or the logs.
  - Every request sends `User-Agent: Regence (+<PUBLIC_BASE_URL>)`. Lichess's terms ask for one request at a time
    and a full minute's pause after a 429: a 429 sets a Redis pause key `oauth:lichess:pause` for 60 s. While it
    is set, `start` refuses with `oauth_busy` and the button tells the player to try again in a minute.
- Regence routes (`src/api/oauth.py`, the same shapes as Google's):
  - `GET /auth/oauth/lichess/start?next=` redirects to Lichess.
  - `GET /auth/oauth/lichess/callback` signs the player in, or sends them to the sign-up form.
  - `GET /auth/oauth/lichess/signup/{token}` and `POST /auth/oauth/lichess/signup` complete a new account.
  - `POST /auth/oauth/lichess/link` (signed in) returns the Lichess address for linking an existing account.
  - `DELETE /auth/oauth/identities/lichess` unlinks it.
  - `GET /auth/oauth/identities` already lists every provider.
- Settings:
  - `LICHESS_OAUTH_ENABLED`: off by default. While it is off, the routes answer `oauth_off` and the button is
    hidden.
  - `LICHESS_OAUTH_CLIENT_ID`: default `regence`.
  - `LICHESS_OAUTH_URL`: default `https://lichess.org`. Tests and development point it at a fake.
  - The redirect address is `PUBLIC_BASE_URL` + the callback path.

**Data model and migrations.**
- `oauth_identities` already has everything needed: provider and subject are unique together, and user and
  provider are unique together.
- The provider CHECK (`OAUTH_PROVIDERS`) gains `lichess`. This is one expand-only migration (drop and recreate the
  CHECK). Its downgrade deletes the `lichess` rows before narrowing the CHECK.
- The subject is the Lichess `id`.

**Invariants.**
1. One Lichess account, one Regence account. The unique key enforces it, and a second sign-up or link of the same
   Lichess account is refused (`oauth_already_registered` or `oauth_identity_taken`). It is never re-pointed.
2. A Lichess account is linked to an existing Regence account only by its owner, while signed in:
   - The link is started by an authenticated request.
   - The pending entry carries the player's id and `token_version`.
   - The callback links under the player's row (FOR NO KEY UPDATE) only if that version is unchanged. A password
     change, a reset or "sign out everywhere" in between voids the link.
3. The callback belongs to the browser that started it. The state lives in an HttpOnly SameSite=Lax cookie and is
   compared in constant time. The pending entry is taken from Redis once (GETDEL), so a repeated callback finds
   nothing.
4. A change of the sign-in secrets unlinks every external sign-in, Lichess included (owner decision 22.12.2026, task
   39.117):
   - This covers a password change, a reset, and the confirmed address being replaced or unlinked.
   - `forget_identities` deletes all providers.
   - The existing exception stays: unbinding the address on a guardian-coded account keeps the identities, because
     the child's account would otherwise have no way in.
   - Adding a first address to an account that had none is not a change of secrets, so nothing is unlinked.
5. Unlinking is allowed only while another way in remains: a confirmed address (for a reset) or another linked
   provider. Otherwise it is refused with `oauth_last_method`. A Lichess-made account has no address and no known
   password, so its only way in is Lichess until the player adds an address.
6. A closed account (waiting for deletion or deleted) does not sign in this way (`oauth_account_closed`).
   Deleting an account erases its identities: rows cascade, and `account.py` already lists `OAuthIdentity`.
7. Kids: a new account made through Lichess fills in the same sign-up form as a password or Google registration.
   - The form asks for the age and the consent to the terms. A player under 16 needs the guardian's consent and a
     guardian code, and kid mode is on (task 39.2).
   - Only the guardian code turns kid mode off, whatever the sign-in method. Linking Lichess changes no protection
     of the account.
8. Nothing player-facing comes from the server. The codes carry a `provider` parameter, and the client names the
   provider in both catalogs.

**Name conflict.** The sign-up form suggests the Lichess user name when the name rules allow it and it is free.
Otherwise the field is empty. The player may change it, and `registration.create_account` decides as for any
registration (`username_taken`, reserved names, the look-alike check).

**State machine.**
- Sign-in or sign-up:
  - `start` writes a pending entry (state, verifier, next).
  - The callback either signs the player in or writes a sign-up token (15 min).
  - Posting the sign-up form creates the account, links it and signs it in.
- Linking: `link start` writes a pending entry (user id, token_version), then the callback links it.
- Forbidden transitions:
  - A callback without its pending entry.
  - A sign-up token used twice, or used from another browser (the sign-up cookie).
  - A link whose `token_version` has moved.
  - A link to a Lichess account that is already someone's.

**Edge cases and failure scenarios. Each has a test in task 55.2.**

| Scenario | Expected |
|---|---|
| Lichess down, slow (timeout 10 s), 5xx, or a non-JSON answer at the token or account endpoint | `oauth_failed`; the player is sent back to the sign-in page with the code; logged with the status |
| 429 from Lichess | `oauth_failed` now; pause key 60 s; `start` answers `oauth_busy` meanwhile |
| The player cancels on Lichess (`error=access_denied`) | `oauth_cancelled` |
| Forged or missing `state`, or a state cookie from another browser | `oauth_failed`, nothing called at Lichess |
| The callback repeated (back button, double click) | `oauth_expired`: the pending entry was taken |
| Code replayed or already used | Lichess refuses, so `oauth_failed` |
| Token revoked before the account read (401) | `oauth_failed` |
| Account answer without `id` | `oauth_failed` |
| Redis lost between `start` and the callback | `oauth_expired`; start again |
| Two tabs signing up with the same Lichess account | The second gets `oauth_already_registered` at the unique key |
| Two players linking the same Lichess account at once | One wins; the other gets `oauth_identity_taken` |
| Password changed between link start and callback | The link is void (`oauth_expired`) |
| Revoking the token fails | The sign-in still succeeds (the token is a year-long credential we never store); logged as a warning |
| Unlinking the last way in | `oauth_last_method` |
| A closed account | `oauth_account_closed` |

**Error handling.**
- Codes: `oauth_off`, `oauth_cancelled`, `oauth_failed`, `oauth_expired`, `oauth_busy` (new), `oauth_account_closed`,
  `oauth_last_method`, `oauth_already_registered`, `oauth_identity_taken` (new). Each takes `provider`.
- The callback never shows a bare error page. It redirects to `/?oauth_error=<code>&oauth_provider=lichess`, as
  Google's does (the client opens the sign-in window with the text).
- Linking from the settings proves the owner like binding an address: the password, or the guardian code on a child's
  account (independent review of 55.2: a stolen session alone must not add a way in that "sign out everywhere" keeps).
- en and uk texts in `frontend/src/i18n/messages/{en,uk}.ts`.

**Accessibility and layout.**
- The Lichess button sits beside the Google one on the sign-in and sign-up pages, and in the settings' sign-in
  methods.
- It is a link with a text label, the provider name: no logo is drawn by us, and none is copied.
- It works by keyboard and fits a 360 px wide phone without wrapping the label.

**Test plan.**
- Unit tests of the pure pieces: next-path safety, challenge, user-name suggestion, the unlink rule over the four
  cases of address and other provider.
- HTTP tests of the client's real path against a fake Lichess (`httpx.MockTransport`): start, then callback, then a
  new account through the sign-up form, then sign-in again. They also cover every row of the scenario table.
- An integration test on real PostgreSQL and Redis (`tests/integration`):
  - two parallel sign-ups of one Lichess account;
  - two parallel links;
  - a link racing a password change.
- A guard test: the access token appears in no log record and in no Redis value written by the flow.

**Metrics, logs, alerts.**
- A log line `oauth_sign_in provider=lichess outcome=signed_in|signup|linked|failed:<code>`, without the user name
  or token.
- The `auth_events` counter (if present) gains the provider label. Task 55.4 builds the funnel from these.

**Rollout plan.**
- The migration ships with the code. The feature is off until `LICHESS_OAUTH_ENABLED=true` (the owner's yes with a
  deploy).
- Rollback: switch it off. The button disappears and linked identities stay unused. Players whose only way in is
  Lichess are listed by a query in DEPLOY.md, so they can be told to add an address before the switch-off.
- No effect on live games: the flow touches only the sign-in routes.
## Monthly refresh of the Lichess dumps: mini-spec (task 54.8)

**What.** `src/services/data_refresh.py` and `scripts/refresh_lichess_data.py`, run by the `data-refresh` service, which
is off until the owner turns its compose profile on. Once a day the service reads Lichess's `sha256sums.txt` (it lists
the puzzle and evaluation dumps; checked on 27.12.2026). A dump whose checksum differs from the last imported one is
refreshed in four steps:
1. check the disk;
2. stream the download, hashing it on the way;
3. verify the hash;
4. import the dump.

**Invariants.**
1. Nothing is imported from a file whose SHA-256 differs from the published list.
2. A failed or interrupted refresh leaves no dump or partial file. The state keeps the last good checksum, so the next
   check retries.
3. The evaluation base is replaced atomically. An API process serves the old file or the new one, never a half-written
   file. A new file that cannot be opened never replaces a working one.
4. The work never takes the live games' share of the machine: it runs at the lowest CPU priority, on at most one core,
   with one database connection.
5. The download never starts without room: free space must cover the dump plus what its import writes, plus a 5 GB
   margin.
6. Every outcome is a log line, and a failure is also sent to the alert webhook.

**Failure scenarios and the tests that prove them** (`tests/test_data_refresh.py`):

| Scenario | Handling | Test |
|---|---|---|
| The same list on the next day | Nothing is downloaded | `test_a_new_dump_is_imported_once_and_remembered` |
| A new month, one dump changed | Only that dump is downloaded and imported | same |
| The published checksum and the file disagree | `checksum_mismatch`: no import, no file left, alert, retried | `test_a_damaged_download_is_never_imported_and_is_tried_again` |
| Disk too full | `no_room`: nothing is downloaded, alert | `test_a_full_disk_downloads_nothing` |
| The download fails (HTTP 503) | `download_failed`: no file left, alert, retried | `test_a_failed_download_or_import_leaves_nothing_and_alerts` |
| The importer fails | `import_failed`: the dump is deleted, alert, retried | same |
| The checksum list is unreachable | `sums_unavailable`: nothing is done | `test_no_checksum_list_no_refresh` |
| The API has the old base mapped while the new one is renamed over it | The old mapping keeps reading; the new file answers after `EVAL_STORE_RECHECK_S` | `test_a_rebuilt_file_answers_within_the_recheck_without_a_restart` (Linux; verified in the backend image) |
| A broken new file | The old store keeps answering | `test_a_broken_new_file_never_replaces_a_working_one` |
| The base is built after the API started | Opened at the next recheck | `test_a_file_built_after_start_is_opened_without_a_restart` |
| The service limits | Profile, at most one core, a memory cap, one connection | `test_the_service_runs_at_low_priority_with_its_own_limits_and_only_when_enabled` |
| A deploy while a rebuild runs | `update.sh` leaves a busy service (`refresh.busy`) on its old image | `test_an_update_never_kills_a_running_refresh` |
| A killed refresh left a dump, partial files and build buckets | Removed under the lock before the disk check | `test_leftovers_of_a_killed_refresh_are_removed_first` |
| The disk fills during the download | `disk_error`: an outcome and an alert, not a crash loop | `test_a_full_disk_while_downloading_is_an_outcome_not_a_crash` |
| The server gives no size | `size_unknown`: no blind download | `test_no_size_means_no_download` |
| A dump whose format changed keeps no record | `import_failed`: the working base stays, the checksum is not recorded | `test_an_empty_rebuild_never_replaces_a_working_base` |
| Two runs at once (the loop and a manual `once`) | flock: the second answers `busy` | `test_a_second_run_waits_for_the_first` (Linux) |
| An unexpected failure in a check | Logged and alerted; the loop waits for the next check | `test_the_loop_survives_an_unexpected_failure` |
| The priority | `os.nice(19)` before any work | `test_the_work_runs_at_the_lowest_priority_before_anything_starts` |
| A move check across a reopen | One base read for both positions | `move_check._stored_pair` reads one store |

**Not proved here.** Two things are left for after the owner's switch-on:
- a measurement of the live-game move latency while a rebuild runs on the server;
- the first real refresh on the server.
