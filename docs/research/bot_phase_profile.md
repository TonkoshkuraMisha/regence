# Strength profile of the historical bots by game phase

Script: `scripts/measure_bot_phases.py` (bot against itself, Stockfish depth-10 evaluator; 3 games per bot, losses capped at 1000 cp).
Table cell: average loss in centipawns / share of moves with a loss >200 cp / share of moves with a loss >100 cp.
Full table: below.

## Findings
- The profile is **uneven**: from move 21 on, the average loss for most bots is 50-75 cp, blunders >200 cp are 5-9% of moves, mistakes >100 cp are 15-22%; in the book and the first moves it is 6-30 cp.
- Even exceptions: `lasker` (10/33/37), `tal` (8/14/30) - their losses are small in every phase.
- The growth of losses after the book is a consequence of Stockfish move selection at UCI_Elo without an error model by rating and phase.
- The sample is small (3 games), so the figures are indicative; acceptance requires a run of at least 50 games per bot.

Conclusion for the regence-engine own engine: the error model must be uniform across the whole game (task M11).

## Full table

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
