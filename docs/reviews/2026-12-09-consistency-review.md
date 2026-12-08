# Regence: one rule for one situation - a consistency review (09.12.2026)

The owner asked (08.12.2026, late evening) for an analysis of the whole project for uniformity and the absence of
contradictions: "players must never feel that in one situation we act one way and in another the opposite; that lasting
feeling of unfairness destroys projects. Everything here is first of all for people - their comfort, convenience and the
joy of playing." This document is that analysis. Its findings are sprint 46 of `ToDo.md`.

## Contents
1. [How the review was made](#1-how-the-review-was-made)
2. [The principle, as rules](#2-the-principle-as-rules)
3. [The life of a game](#3-the-life-of-a-game)
4. [Ratings, results and tables](#4-ratings-results-and-tables)
5. [People and communication](#5-people-and-communication)
6. [The interface and its words](#6-the-interface-and-its-words)
7. [Decisions the owner is asked to take](#7-decisions-the-owner-is-asked-to-take)
8. [Order of work](#8-order-of-work)

## 1. How the review was made

- `dev` after the second cold pass and its fixes (09.12, `d94c5a7e`), read by four independent read-only reviewers, one
  area each: the life of a game in every mode; ratings, results and tables; people and communication; the interface and
  its words. Each compared, situation by situation, how every place of the site handles the same thing, and reported
  only what it read in code or documents, with references.
- A difference is a finding only if a player can meet both sides of it. Each finding is marked:
  - **defect** - two places disagree and nothing records that they should;
  - **decided** - an owner decision makes the places differ on purpose; the finding is then about the explanation the
    player gets, not the rule;
  - **question** - the right single rule is the owner's choice (section 7).
- The 08.12 decision "if no move has been made, a game can always be cancelled" was taken during this review and is
  applied in it (task 44.7).

## 2. The principle, as rules

What the findings below have in common is the absence of one shared rule: each channel, mode or table decided on its
own. The fix is the same each time - one rule, one function, one word - and a guard test where it can be checked
mechanically, so the next feature cannot drift again.

| # | One rule | What it replaces |
|---|---|---|
| U-1 | A game nobody has moved in can always be cancelled: no result, no rating, no points - in every mode. | abort in PvP only, a saved loss in the ladder and tournaments, a refusal in arenas |
| U-2 | Every way a game can end without being played out (no-show, abandon, flag at move 0, cancel) means the same in every mode, and the result screen says exactly what counted. | "aborted" on the screen while the arena table shows a win |
| U-3 | Every irreversible action (resign, delete, remove a person, leave, withdraw) asks once, in the same dialog, with the same words and colour. | confirms in some places, one click in others, four styles of "danger" |
| U-4 | Every ranking is built on one filter: a live, real, fair-play, open account, and the child-privacy rule. | three different filters; cheaters and closed accounts in the monthly league |
| U-5 | A block means the same on every channel, in both directions, and can be set from anywhere the other player appears. | DM-only blocking, feed and study room partly outside it |
| U-6 | Text written for others passes one guard per channel (civility, chat ban, length), with one refusal per situation that says what to do and until when. | three ban texts, a "send for review" promise with no button |
| U-7 | Nothing that changes a player's numbers is silent: a rating change, a refund, a no-show's points, a draw worth nothing. | refunds without a word, tournament ratings the guide denies |
| U-8 | One term per concept in each language, one way to show a name, a time and a rating. | "Abort game" / "Скасувати гру" / "партію"; 12-hour and 24-hour clocks side by side |

## 3. The life of a game

| ID | Situation | What differs (references) | Status |
|---|---|---|---|
| K-1 | Cancel before any move | PvP: abort until the second ply. Arena: refused (`arena_no_abort`, `src/api/websockets.py` abort action; guide section 5), yet the arena board shows the Abort button (`GameControlsPanel.tsx`, no arena check), which the server then refuses. Bot games: none until 08.12; ladder and tournament: leaving before move 1 was a saved, rated loss. Correspondence and simuls: no cancel. Chess960 against the bot: no end button at all. | Bot games done (44.7: #714, #716). Arena: **question** Q-1. Correspondence and simul: K-1b in sprint 46. |
| K-2 | A first-move no-show | PvP: an unrated abort (task 42.4). Arena: the `games` row says aborted, but the arena gives the opponent a win and points (`arena.py`, `on_game_aborted`); the screen says "aborted, rating unchanged". Ladder and tournament: a flag at move 0 is a saved rated loss. Casual bot game: unsaved. | **question** Q-2; the screen wording is a defect either way |
| K-3 | The clock before the first move | PvP: a 30 s first-move window, then an abort. Bot games: the player's clock runs from creation with no first-move rule, so a distracted player loses on time - rated in the ladder (the owner's screenshot of 08.12: 02:47 before any move). | **question** Q-3 |
| K-4 | Resign | Main board and Chess960 against a person ask (with two different texts); correspondence, simul boards and mini-game rooms resign in one click (`CorrespondenceGamePage.tsx`, `MiniGameRoom.tsx`) - a correspondence game with days of thought ends on a stray click. | defect - U-3 |
| K-5 | Draw offers | PvP: one offer per position, the button disabled before ply 2 but the server accepts it. Ladder and tournament: no offers at all ("a draw on the board only"). Correspondence: no limit after a decline. Arena: an agreed draw before 20 plies is worth 0 points - said only in the rules text, not when the player accepts. | defect (server check, correspondence limit, the arena warning); ladder/tournament **decided** - say it before the game |
| K-6 | Take-back and pause | Casual bot games allow both; ladder and tournaments lock them; live games have neither. | **decided** (22.11) - wording only |
| K-7 | Rematch | PvP keeps colours swapped and the control but silently drops odds (P2-07); an arena rematch becomes a plain game outside the arena while the screen still looks like the arena; casual bot games keep odds; tournaments hide the rematch. | defect - a rematch keeps the game, or the button says what changes; no rematch inside an arena ("back to the arena") |
| K-8 | What is saved | Chess960 against the bot is not stored at all (the page says "unrated", not "unsaved"); a casual bot game resigned at move 0 says "You resigned" and saves nothing. | defect - U-2 vocabulary |
| K-9 | Chess960 against the bot | No resign, draw, clock or rematch controls; promotion always to a queen (E-9). | defect |

## 4. Ratings, results and tables

| ID | Concept | What differs (references) | Status |
|---|---|---|---|
| R-1 | Who enters a table | `player_kinds.ranked_players()` (live, real, open, fair-play) is used by the rating leaderboard, the timed-puzzle tables and the legends week only. The monthly arena league (`arena_league.py`) filters bots alone - a cheater or a closed account keeps scoring there while the arena table and the Cup drop them. Closed (deletion-pending) accounts disappear from feeds and search but appear by name in arena standings, the league, puzzle tables, team rosters and the legends week. | defect - U-4, one filter and a guard test |
| R-2 | Children in tables | Hidden in the rating leaderboard, shown in the other tables. | **decided** - in progress (44.5 step 2); the guard of R-1 covers it |
| R-3 | "Bot games do not change ratings" | The guide says so (section 5); tournaments against bots (decided 15.4) and arena games filled by a house bot (decided 06.12) do change the player's rating. | **decided** - the guide contradicts itself; one sentence fixes it |
| R-4 | The rating chart | Tournament games against bots change the rating but never appear on the chart (it needs both players' ratings); refunds after a cheater never appear either; `rating_history` is written by PvP games only. | defect - the chart from one ledger written by every rating change |
| R-5 | Refunds after a cheater | Only rated PvP points come back; arena points, streaks, tournament, league and Cup places do not; the victim is not told. | defect - say what is restored, notify the player |
| R-6 | Provisional ratings | "?" only next to one's own blitz rating in the header; the leaderboard lists provisional ratings and even never-played self-declared starting ratings (up to 1850) as if established. | defect - one `RatingBadge` with "?" wherever a rating shows; one rated game to be listed |
| R-7 | Three rating systems | PvP (30 games provisional, K 20/10, floor 100), puzzles (30, K 20, floor 400; a hint halves a gain but never a loss), ladder (10, K 24, floor 100 as a bare number). None of it is told. | defect (named constants, one module); the hint asymmetry is a **question** Q-6 |
| R-8 | The same help, different penalties | An engine hint in a ladder game: "not counted"; in a tournament game: a rated loss. Both deliberate, neither compared for the player. | **decided** - say it before the game starts |
| R-9 | "Games played" | Five definitions: profile stats (completed, with a PGN, not simulated), activity calendar (completed only), achievements, arena game counts (including byes and no-shows), rated-only for club titles. | defect - one `finished_games()`, and "rated games" named as such |
| R-10 | Swiss points | The Conference Cup counts every arena format of the month, the monthly league only the "arena" format (with a reason). The same points count for the country and not for the player. | defect - one eligibility rule |
| R-11 | Ties | Five tie-break orders, one of them nondeterministic (the rating leaderboard has no secondary key); none is shown under its table. | defect - a deterministic key and one line under each table |

## 5. People and communication

| ID | Rule | What differs (references) | Status |
|---|---|---|---|
| S-1 | Chat bans | A moderator's chat ban stops DMs, posts, comments, game and study chat, but not club texts, team names or the study room's question prompts. Three ban messages, none saying until when (the date is known: `chat_banned_until`). | defect - U-6 |
| S-2 | The insult filter | DMs, posts and comments: refuse, then "send anyway" holds for review. Study chat: refuse only. Club and team texts: refuse with the same code whose text promises "send it for review" - with no button. Game chat: unfiltered (decided 39.14). | defect (the club/team code), decided (game chat) |
| S-3 | Blocking is hard to reach | Only inside a DM thread, whose whole router is closed to children - a child cannot block anyone. The guide says "block from a profile", which does not exist. | defect - U-5; whether a child may block: **question** Q-4 |
| S-4 | What a block covers | Both ways: DM, game chat, challenges, correspondence, simul and club joins. Partly: the feed (one's following feed filters, profile posts, direct links and comments do not; commenting is closed only one way). Not at all: the study room, teams. | defect - U-5 (some parts are in 45.16) |
| S-5 | How a block is explained | DM: "you blocked them" or a neutral refusal; challenges, correspondence, clubs and simuls: one code for both directions that says the other "does not accept challenges" - false when the asker is the blocker, and the wrong word for joining a club. | defect - one `contact_rules.refusal` |
| S-6 | Held texts | A dismissed held text stays "waiting" forever; release and dismiss are not told to the author; the overturn of a chat ban clears a later, separate ban (`moderation._overturn`). | defect (the last one is a bug) |
| S-7 | Withdrawing one's own text | Posts and comments can be deleted; a direct message cannot; no text can be edited. | **question** Q-5 |
| S-8 | Reporting | Not reportable: study chat and questions, club texts, team names. Reporting by name finds any account, so 404 versus 201 tells whether a child's account exists. | the unreportable channels: defect; the lookup: **decided** (owner, 08.12.2026: a report about a child stays possible - safety matters more than hiding that the account exists) |
| S-9 | Writing limits | Hourly quotas apply only to restricted players; game chat has a hard limit for everyone; challenges have per-target limits, messages none. | defect - one limits registry, stricter for restricted players |
| S-10 | A deleted account | Shown as a raw `deleted_17` link that leads to "user not found". | defect - one display rule ("Deleted player") |
| S-11 | Notifications | No per-kind control; old notifications from a player one later blocked stay; kid and block checks only at the sender's side. | defect (a final guard in `notifications.record`); per-kind settings later |

## 6. The interface and its words

| ID | What differs (references) | Status |
|---|---|---|
| I-1 | Confirmation of destructive actions: deleting a post, an import, a repertoire, a club, one's account, withdrawing from a tournament ask; deleting a comment (whose post asks), removing a student, deleting homework, revoking an invite, withdrawing a correspondence challenge do not. Browser `confirm` dialogs next to the site's own `Modal`. | defect - U-3 |
| I-2 | "Danger" looks four ways (the `Button` danger variant, hand-made red and rose buttons, a plain button for resign in mini-game rooms). | defect - U-3 |
| I-3 | The same action, different words: "Draw" / "Offer a draw"; "Abort game" / "Abort"; uk "Скасувати гру" on the button and "партію" in every message about it; "Здати турнір?" for "Withdraw". | defect - U-8 |
| I-4 | Promotion: a dialog on the main board, a second implementation in puzzles, always a queen in Chess960. | defect |
| I-5 | Time: 24-hour on the profile, the browser's 12-hour "3:45 PM" in messages, the feed and moderation logs. | defect - one `formatDateTime` |
| I-6 | Names link to the profile in the leaderboard, profile and viewer, but are plain text in arena standings, the league, the podium, the legends week and tournament celebrations; the club list links with its own code, bypassing the child-privacy rule. | defect - `PlayerNameLink` everywhere |
| I-7 | Errors reach the player as a toast, an inline alert or a browser `alert` (the sign-in window). | defect - toast for failed actions, inline only for forms |
| I-8 | Ukrainian: "Скасувати" means cancel, abort a game, undo a move and drop a premove; "Назад" means undo and back; three names for Chess960; "До лобі" and "До головної дошки" for the same place; three titles use "ти" where the whole site says "ви". English: "colors" 16 times and "colours" 22 times. | defect - the glossary below, enforced by `glossary.test.ts` |

**Glossary proposal** (one term per concept; the owner confirms - Q-7):

| Concept | en | uk |
|---|---|---|
| a chess game | game | партія |
| cancel a game before the 2nd move | Abort game | Скасувати партію |
| cancel a dialog | Cancel | Скасувати |
| take back a move | Take back | Повернути хід |
| undo in analysis | Undo | Крок назад |
| resign | Resign | Здатися |
| withdraw from a tournament | Withdraw | Вийти з турніру |
| offer a draw | Offer a draw | Запропонувати нічию |
| decline | Decline | Відхилити |
| dismiss a notice | Dismiss | Закрити |
| rematch | Rematch | Реванш |
| lobby (open challenges) | Lobby | Лобі |
| Chess960 | Chess960 | Шахи Фішера (960) |
| spelling | US: colors | - |

## 7. Decisions the owner is asked to take

| # | Question | Options |
|---|---|---|
| Q-1 | Arena: cancel before any move (decision 33.1 forbade it: "an inconvenient opponent could be skipped"; the 08.12 decision says "always and everywhere"). | (a) allowed before any move, the pair goes back to the pool, no points; (b) allowed, but the one who cancels counts as a no-show; (c) not in arenas - and the button is hidden there. |
| Q-2 | Arena first-move no-show: today a win and points for the one who came, "aborted" on the screen. | (a) keep the win and say it on the screen; (b) no game: nobody scores, the one who came is paired again at once. |
| Q-3 | Bot games: the clock before the player's first move. | (a) the clock starts with the player's first move (as on most sites); (b) the same 30 s window as PvP, then a cancel. |
| Q-4 | May a child block another player? | Today no (the block lives in the DM section, closed to children). |
| Q-5 | May a player delete a sent direct message? | (a) yes, for both sides, the moderator's copy of a reported message stays; (b) no. |
| Q-6 | Puzzle rating: a hint halves the gain but never the loss. | (a) keep, and say it; (b) a hint also halves the loss. |
| Q-7 | The glossary above (in particular "Скасувати партію" for abort, and US spelling). | confirm or correct |

## 8. Order of work

Sprint 46 of `ToDo.md`, after the open P1s:

1. **Fairness first** (what a player can lose): R-1 one ranking filter with a guard; S-6 the overturn bug; K-4 and
   I-1/I-2 one confirm for every irreversible action; K-2 the no-show wording.
2. **Silent rules made visible**: R-3, R-5, R-8, K-5 (the arena early-draw warning), R-11 ties, R-6 provisional "?".
3. **One rule per channel**: S-1/S-2 the text guard, S-3/S-4/S-5 blocks, S-9 limits, S-10 deleted accounts, S-11.
4. **One word, one look**: the glossary with its guard (I-3, I-8), I-4 promotion, I-5 time, I-6 names, I-7 errors.
5. **After the owner's answers**: Q-1 to Q-7.
