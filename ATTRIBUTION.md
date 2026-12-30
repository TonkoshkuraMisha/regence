# Third-party works in the project: authors and licences

Project rule: an asset (piece set, portrait, sound, texture, font, database) is added only together with an
entry in this file — source, author, licence. If there is no clear licence that allows use in any project, the
asset is not added. `tests/test_assets_licensing.py` checks that this file matches the repository contents; the
same list is shown to users on the `/about` page.

## Chess engine

| What | Author | Licence | How it is used |
|---|---|---|---|
| [Stockfish](https://github.com/official-stockfish/Stockfish) | The Stockfish developers | GPL-3.0 | A separate program, launched through `EnginePool`; unmodified. In the Docker image it is installed with the Debian package `stockfish`; locally — `scripts/setup_stockfish.py` (the `bin/` folder is not in git). |

## Piece sets — `frontend/public/assets/pieces/`

Downloaded by `scripts/setup_piece_sets.py` from the repository [lichess-org/lila](https://github.com/lichess-org/lila);
authors and licences are as in its [COPYING.md](https://github.com/lichess-org/lila/blob/master/COPYING.md).

| Folder | Author | Licence |
|---|---|---|
| `chessnut` | Alexis Luengas | Apache-2.0 |
| `fantasy` | Maurizio Monge | MIT |
| `rhosgfx` | RhosGFX | CC0-1.0 |
| `celtic` | Maurizio Monge | MIT |
| `spatial` | Maurizio Monge | MIT |
| `papercut` | Nikolay Anzarov | CC-BY-4.0 |
| `totoy` | Kosal Sen | CC-BY-4.0 |
| `firi` | James Faure | CC-BY-4.0 |
| `shapes` | flugsio | CC-BY-SA-4.0 |
| `lewis` | regence, own drawing inspired by the 12th-century Lewis chessmen (public domain); `scripts/build_lewis_pieces.py` | CC0-1.0 |

Player avatars (task 18.4; task 48.30) are pictures bundled with the site on a coloured background
(`frontend/src/config/avatars.ts`, `frontend/src/components/PlayerAvatar.tsx`): a piece of any piece set above except
`shapes` (licences as in the table), or an illustrated portrait. The portraits are drawn once from free avatar styles of
DiceBear (`@dicebear/core`, MIT; `@dicebear/styles`, each style under its artist's licence, LICENSE.md of the package) by
`frontend/scripts/build-avatars.mjs` and served from our own server; no outside avatar service is called and no player's
name leaves the site.

| Folder `frontend/public/assets/avatars/` | Style and artist | Licence |
|---|---|---|
| `lorelei/` | "Lorelei" by Lisa Wischofsky (https://www.figma.com/community/file/1198749693280469639) | CC0-1.0 |
| `notionists/` | "Notionists" by Zoish (https://heyzoish.gumroad.com/l/notionists) | CC0-1.0 |
| `peeps/` | "Open Peeps" by Pablo Stanley (https://www.openpeeps.com/) | CC0-1.0 |
| `adventurer/` | "Adventurer" by Lisa Wischofsky (https://www.figma.com/community/file/1184595184137881796) | CC-BY-4.0 |
| `micah/` | "Micah" (Avatar Illustration System) by Micah Lanier (https://www.figma.com/community/file/829741575478342595) | CC-BY-4.0 |

The `adventurer/` and `micah/` portraits are remixes (a choice of their parts by `build-avatars.mjs`) of the works above,
licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).

App icons (task 24.2, `frontend/public/icons/`: `icon.svg`, PNG 192/512, maskable, `apple-touch-icon.png`) — the
knight of the `rhosgfx` set (CC0-1.0) on regence's own background and frame; built by `scripts/dev/build_pwa_icons.mjs`.

Removed as non-free: `alpha` (Eric Bentzen, "free for personal non commercial use"), `maestro` (sadsnake1,
CC BY-NC-SA 4.0), and a set of unknown origin that lay in the folder root and in `classic/`.

Removed as copyleft (owner decision 7.9 of 01.12.2026, task 36.3: not served until a lawyer decides): `merida` and
`cburnett` (GPL-2.0-or-later), `mpchess` (GPL-3.0-or-later), `pirouetti`, `pixel` and `letter` (AGPL-3.0-or-later),
and the project's `outline` set derived from `merida`. A player's saved choice moves to a free set; the classic
look is now `chessnut` (Apache-2.0).

## Chess player portraits — `frontend/public/assets/champions/`

Downloaded by `scripts/download_champions.py` from Wikimedia Commons (a reduced copy 500 pixels wide) and only
under a free licence; manifest — `frontend/src/config/portraitCredits.json`. Works under CC BY-SA are distributed
on the same terms. The copies of seven portraits in `frontend/src/assets/champions/` are the same files.

| File | Source file on Wikimedia Commons | Author | Licence |
|---|---|---|---|
| `philidor.jpg` | [Francois-Andre Danican Philidor.jpg](https://commons.wikimedia.org/wiki/File:Francois-Andre_Danican_Philidor.jpg) | Augustin de Saint-Aubin | Public domain |
| `labourdonnais.jpg` | [Louisdelabourdonnais.jpg](https://commons.wikimedia.org/wiki/File:Louisdelabourdonnais.jpg) | The original uploader was Jaapvanderkooij at Dutch Wikipedia. | Public domain |
| `staunton.jpg` | [Howard-Staunton-ILN.jpeg](https://commons.wikimedia.org/wiki/File:Howard-Staunton-ILN.jpeg) | R. & E. Taylor (Firm) / After Thomas Dewell Scott | Public domain |
| `anderssen.jpg` | [Anderssen, Adolf "-5" - DPLA - 9ca464339f18b3d8be87fccc68c3ee73 (cropped).jpg](https://commons.wikimedia.org/wiki/File:Anderssen,_Adolf_%22-5%22_-_DPLA_-_9ca464339f18b3d8be87fccc68c3ee73_(cropped).jpg) | Unknown author | Public domain |
| `morphy.jpg` | [PaulmorphyHair.jpg](https://commons.wikimedia.org/wiki/File:PaulmorphyHair.jpg) | Unknown author | Public domain |
| `paulsen.jpg` | [LouisPaulsen.jpg](https://commons.wikimedia.org/wiki/File:LouisPaulsen.jpg) | The original uploader was Miastko at German Wikipedia. | Public domain |
| `zukertort.jpg` | [Zukertort, Johannes Hermann "-1" - DPLA - 178f6bd2074f2347becb2e4ebeabd45b (cropped).jpg](https://commons.wikimedia.org/wiki/File:Zukertort,_Johannes_Hermann_%22-1%22_-_DPLA_-_178f6bd2074f2347becb2e4ebeabd45b_(cropped).jpg) | Unknown author | Public domain |
| `Steinitz.jpg` | [Steinitz, William-4 - DPLA - 9eeab9ac335135c24b69ab7e36fc5354 (cropped).jpg](https://commons.wikimedia.org/wiki/File:Steinitz,_William-4_-_DPLA_-_9eeab9ac335135c24b69ab7e36fc5354_(cropped).jpg) | Schumann, Fritz | Public domain |
| `Lasker.jpg` | [Bundesarchiv Bild 102-00457, Emanuel Lasker.jpg](https://commons.wikimedia.org/wiki/File:Bundesarchiv_Bild_102-00457,_Emanuel_Lasker.jpg) | Unknown author | CC BY-SA 3.0 de |
| `Rubinstein.jpg` | [Akiba-Rubinstein.png](https://commons.wikimedia.org/wiki/File:Akiba-Rubinstein.png) | Unknown author | Public domain |
| `Capablanca.jpg` | [José Raúl Capablanca 1931.jpg](https://commons.wikimedia.org/wiki/File:Jos%C3%A9_Ra%C3%BAl_Capablanca_1931.jpg) | Unknown author (Keystone-France) | Public domain |
| `Alekhine.jpg` | [Alexandre Alekhine Color.jpg](https://commons.wikimedia.org/wiki/File:Alexandre_Alekhine_Color.jpg) | Alexandre_Alekhine_01.jpg: George Grantham Bain Collection (Library of Congress) derivative work: JesusAngelRey (talk) | Public domain |
| `Euwe.jpg` | [Max Euwe (1945).jpg](https://commons.wikimedia.org/wiki/File:Max_Euwe_(1945).jpg) | Theo van Haren Noman / Anefo | CC BY-SA 3.0 nl |
| `Keres.jpg` | [Hoogoven Schaaktoernooi Keres, Bestanddeelnr 922-0145.jpg](https://commons.wikimedia.org/wiki/File:Hoogoven_Schaaktoernooi_Keres,_Bestanddeelnr_922-0145.jpg) | Eric Koch for Anefo | CC0 |
| `Botvinnik.jpg` | [Mikhail Botvinnik 1962.jpg](https://commons.wikimedia.org/wiki/File:Mikhail_Botvinnik_1962.jpg) | Harry Pot for Anefo | CC BY-SA 3.0 nl |
| `Geller.jpg` | [Efim Geller 1977b.jpg](https://commons.wikimedia.org/wiki/File:Efim_Geller_1977b.jpg) | Suyk, Koen / Anefo | CC0 |
| `Korchnoi.jpg` | [Max Euwe Schaakvierkamp in Amsterdam Kortsjnoj (close), Bestanddeelnr 933-9735 (cropped).jpg](https://commons.wikimedia.org/wiki/File:Max_Euwe_Schaakvierkamp_in_Amsterdam_Kortsjnoj_(close),_Bestanddeelnr_933-9735_(cropped).jpg) | Bart Molendijk / Anefo | CC0 |
| `Smyslov.jpg` | [Interpolisschaaktoernooi Tilburg 1819 Smyslov aan zet, Bestanddeelnr 929-3630.jpg](https://commons.wikimedia.org/wiki/File:Interpolisschaaktoernooi_Tilburg_1819_Smyslov_aan_zet,_Bestanddeelnr_929-3630.jpg) | Koen Suyk / Anefo | CC0 |
| `Tal.jpg` | [Hoogovenschaaktoernooi, de Rus M. Tal, Bestanddeelnr 920-9788.jpg](https://commons.wikimedia.org/wiki/File:Hoogovenschaaktoernooi,_de_Rus_M._Tal,_Bestanddeelnr_920-9788.jpg) | Ron Kroon for Anefo | CC0 |
| `Petrosian.jpg` | [Tigran Petrosian 1962.jpg](https://commons.wikimedia.org/wiki/File:Tigran_Petrosian_1962.jpg) | Harry Pot / Anefo | CC0 |
| `Spassky.jpg` | [Dhr. Boris Spassky, Bestanddeelnr 932-7320.jpg](https://commons.wikimedia.org/wiki/File:Dhr._Boris_Spassky,_Bestanddeelnr_932-7320.jpg) | Rob Bogaerts for Anefo | CC0 |
| `Fischer.jpg` | [Bobby Fischer 1972.jpg](https://commons.wikimedia.org/wiki/File:Bobby_Fischer_1972.jpg) | Bert Verhoeff for Anefo | CC0 |
| `Karpov.jpg` | [Anatoly Karpov 2017 april.jpg](https://commons.wikimedia.org/wiki/File:Anatoly_Karpov_2017_april.jpg) | Veni Markovski | CC BY-SA 4.0 |
| `Kasparov.jpg` | [Garry Kasparov European Union 2023 (cropped).jpg](https://commons.wikimedia.org/wiki/File:Garry_Kasparov_European_Union_2023_(cropped).jpg) | Lukasz Kobus | CC BY 4.0 |
| `Kramnik.jpg` | [Candidates Tournament 2018, Vladimir Kramnik.jpg](https://commons.wikimedia.org/wiki/File:Candidates_Tournament_2018,_Vladimir_Kramnik.jpg) | Vladimir Barskij | CC BY-SA 3.0 |
| `Anand.jpg` | [Viswanathan Anand (2016).jpeg](https://commons.wikimedia.org/wiki/File:Viswanathan_Anand_(2016).jpeg) | Wolfgang Jekel | CC BY 2.0 |
| `Carlsen.jpg` | [Magnus Carlsen in 2025.jpg](https://commons.wikimedia.org/wiki/File:Magnus_Carlsen_in_2025.jpg) | Miroslav.vajdic | CC BY 4.0 |
| `Ding.jpg` | [DingLiren24a.jpg](https://commons.wikimedia.org/wiki/File:DingLiren24a.jpg) | Stefan64 | CC BY-SA 3.0 |
| `Chigorin.jpg` | [Mikhail Ivanovich Chigorin.jpg](https://commons.wikimedia.org/wiki/File:%D0%9C%D0%B8%D1%85%D0%B0%D0%B8%D0%BB_%D0%98%D0%B2%D0%B0%D0%BD%D0%BE%D0%B2%D0%B8%D1%87_%D0%A7%D0%B8%D0%B3%D0%BE%D1%80%D0%B8%D0%BD.jpg) | Unknown author | Public domain |
| `Tarrasch.jpg` | [Tarrasch, Siegbert-2 - DPLA - 224f35dc323734bf355cc7c94d0ded68 (cropped).jpg](https://commons.wikimedia.org/wiki/File:Tarrasch,_Siegbert-2_-_DPLA_-_224f35dc323734bf355cc7c94d0ded68_(cropped).jpg) | Unknown author | Public domain |
| `Pillsbury.jpg` | [Pillsbury, Harry Nelson, as a Young Man - DPLA - bcd01a18c987fea609e21f290ce181be (cropped).jpg](https://commons.wikimedia.org/wiki/File:Pillsbury,_Harry_Nelson,_as_a_Young_Man_-_DPLA_-_bcd01a18c987fea609e21f290ce181be_(cropped).jpg) | Unknown author | Public domain |
| `Marshall.jpg` | [Frank Marshall (chess player).jpg](https://commons.wikimedia.org/wiki/File:Frank_Marshall_(chess_player).jpg) | Oxford and Dilhoff | Public domain |
| `Nimzowitsch.jpg` | [Aron Nimzowitsch.jpg](https://commons.wikimedia.org/wiki/File:Aron_Nimzowitsch.jpg) | Not mentioned | Public domain |
| `Reti.jpg` | [RichardReti.jpg](https://commons.wikimedia.org/wiki/File:RichardReti.jpg) | Unknown author | Public domain |
| `Tartakower.jpg` | [Ksawery Tartakower.jpg](https://commons.wikimedia.org/wiki/File:Ksawery_Tartakower.jpg) | Unknown author | Public domain |
| `Gukesh.jpg` | [Gukesh in 2025 (cropped).jpg](https://commons.wikimedia.org/wiki/File:Gukesh_in_2025_(cropped).jpg) | Frans Peeters | CC BY-SA 2.0 |
| `Sindarov.jpg` | [Javokhir Sindarov at the Naroditsky Memorial Rapid and Blitz 2026.jpg](https://commons.wikimedia.org/wiki/File:Javokhir_Sindarov_at_the_Naroditsky_Memorial_Rapid_and_Blitz_2026.jpg) | ChessKelly | CC BY 4.0 |
| `Ivanchuk.jpg` | [VasylIvanchuk23a.jpg](https://commons.wikimedia.org/wiki/File:VasylIvanchuk23a.jpg) | Stefan64 | CC BY-SA 3.0 |
| `Ponomariov.jpg` | [Ruslan Ponomariov.jpg](https://commons.wikimedia.org/wiki/File:Ruslan_Ponomariov.jpg) | JaVe.StAr | CC BY 4.0 |
| `Kasimdzhanov.jpg` | [Rustam Kasimdzhanov at the 46th FIDE Chess Olympiad (2).jpg](https://commons.wikimedia.org/wiki/File:Rustam_Kasimdzhanov_at_the_46th_FIDE_Chess_Olympiad_(2).jpg) | TheBoburshokh | CC BY 4.0 |
| `Topalov.jpg` | [Veselin Topalov 2013.jpg](https://commons.wikimedia.org/wiki/File:Veselin_Topalov_2013.jpg) | Przemysław Jahr | CC BY-SA 3.0 |
| `Bronstein.jpg` | [David Bronstein in 1954.jpg](https://commons.wikimedia.org/wiki/File:David_Bronstein_in_1954.jpg) | Joop van Bilsen / Anefo | CC0 |
| `Bogoljubow.jpg` | [Bogoljubow 1925.jpg](https://commons.wikimedia.org/wiki/File:Bogoljubow_1925.jpg) | Unknown author | Public domain |
| `Schlechter.jpg` | [Schlechter, Carl 1896 - DPLA - 832da5245429c37f5e2ffcdf1fa3b902 (cropped).jpg](https://commons.wikimedia.org/wiki/File:Schlechter,_Carl_1896_-_DPLA_-_832da5245429c37f5e2ffcdf1fa3b902_(cropped).jpg) | Schumann, Fritz | Public domain |
| `Short.jpg` | [Nigel Short (2018).jpg](https://commons.wikimedia.org/wiki/File:Nigel_Short_(2018).jpg) | GibChess | CC BY 3.0 |
| `Timman.jpg` | [Jan Timman 1984 Saloniki.jpg](https://commons.wikimedia.org/wiki/File:Jan_Timman_1984_Saloniki.jpg) | GFHund | CC BY 3.0 |
| `Kamsky.jpg` | [GataKamsky24.jpg](https://commons.wikimedia.org/wiki/File:GataKamsky24.jpg) | Stefan64 | CC BY-SA 3.0 |
| `Leko.jpg` | [Peter Leko at the 46th FIDE Chess Olympiad.jpg](https://commons.wikimedia.org/wiki/File:Peter_Leko_at_the_46th_FIDE_Chess_Olympiad.jpg) | Yunfan Zhao / lichess.org | CC BY-SA 4.0 |
| `Gelfand.jpg` | [Boris Gelfand in 2026.jpg](https://commons.wikimedia.org/wiki/File:Boris_Gelfand_in_2026.jpg) | TheBoburshokh | CC0 |
| `Caruana.jpg` | [Fabiano Caruana in 2025.jpg](https://commons.wikimedia.org/wiki/File:Fabiano_Caruana_in_2025.jpg) | Frans Peeters | CC BY-SA 2.0 |

The same portraits (only public domain and CC0 from the table above: Philidor, Staunton, Zukertort, Marshall, Keres,
Rubinstein, Paulsen, Labourdonnais; Morphy, Capablanca, Alekhine, Steinitz, Tal, Tarrasch, Pillsbury, Anderssen), as
small sepia images, serve as the background of the "Maintenance" page (`frontend/public/maintenance.html`) and the
waiting page (`ops/landing`); built by `scripts/dev/build_error_pages.py`. CC BY-SA and CC BY works are not used on
these pages.

## Sounds and textures

| What | Source | Licence |
|---|---|---|
| Move and alert sounds | Synthesised in the browser (`frontend/src/services/soundEngine.ts`), no recordings | own work |
| `frontend/public/assets/textures/wood-grain.svg` | Project procedural graphics (SVG filter) | own work, CC0-1.0 |
| `frontend/public/assets/textures/wood-fine.svg` | Project procedural graphics (SVG), fine wood fibres (oak, cherry, ebony) — task 18.1 boards | own work, CC0-1.0 |
| `frontend/public/assets/textures/marble.svg` | Project procedural graphics (SVG), marble veining (white and green) — task 18.1 boards | own work, CC0-1.0 |
| `frontend/public/assets/textures/stone.svg` | Project procedural graphics (SVG), stone grain — task 18.1 boards | own work, CC0-1.0 |
| `frontend/public/assets/textures/brushed-metal.svg` | Project procedural graphics (SVG), brushed metal — task 18.1 boards | own work, CC0-1.0 |
| `frontend/public/assets/textures/leather.svg` | Project procedural graphics (SVG), leather texture — task 18.1 boards | own work, CC0-1.0 |
| `frontend/public/assets/textures/paper.svg` | Project procedural graphics (SVG), old paper — task 18.1 boards | own work, CC0-1.0 |
| `frontend/public/assets/textures/chalk.svg` | Project procedural graphics (SVG), chalk dust (school blackboard) — task 18.1 boards | own work, CC0-1.0 |
| `frontend/public/assets/textures/stained-glass.svg` | Project procedural graphics (SVG), stained-glass leading — task 18.1 boards | own work, CC0-1.0 |
| `frontend/public/assets/textures/glass.svg` | Project procedural graphics (SVG), glass glare — task 18.1 boards | own work, CC0-1.0 |
| `frontend/public/assets/textures/hatch.svg` | Project procedural graphics (SVG), newspaper diagram hatching — task 18.1 boards | own work, CC0-1.0 |
| `frontend/public/assets/patterns/celtic.svg` | Embossed page-background tile (SVG), Celtic knot — task 18.1 | own work, CC0-1.0 |
| `frontend/public/assets/patterns/map.svg` | Embossed page-background tile (SVG), antique map — task 18.1 | own work, CC0-1.0 |
| `frontend/public/assets/patterns/manuscript.svg` | Embossed page-background tile (SVG), manuscript — task 18.1 | own work, CC0-1.0 |
| `frontend/public/assets/patterns/circuit.svg` | Embossed page-background tile (SVG), circuit board — task 18.1 | own work, CC0-1.0 |
| `frontend/public/assets/patterns/bauhaus.svg` | Embossed page-background tile (SVG), Bauhaus geometry — task 18.1 | own work, CC0-1.0 |
| `frontend/public/assets/patterns/marble.svg` | Embossed page-background tile (SVG), marble veining — task 18.1 | own work, CC0-1.0 |
| `frontend/public/assets/patterns/leaves.svg` | Embossed page-background tile (SVG), autumn leaves and chestnuts — task 31.1 | own work, CC0-1.0 |
| `frontend/public/assets/patterns/parquet.svg` | Embossed page-background tile (SVG), herringbone parquet — task 31.1 | own work, CC0-1.0 |
| `frontend/public/assets/patterns/notebook.svg` | Embossed page-background tile (SVG), squared notebook — task 31.1 | own work, CC0-1.0 |
| The regence logo: emblem and app icons (`frontend/public/brand/emblem.svg` = `frontend/public/favicon.svg`, generated by `scripts/dev/build_emblem.mjs`; `frontend/public/icons/*` rendered from it) | Drawn for the project: an ivory knight inside a laurel wreath tied with a gold ribbon | own work, CC0-1.0 |
| Marks after a name: the patron's wreath with the monogram R and the tournament cups (`frontend/src/components/brand/WreathBadge.tsx`, `SponsorBadge.tsx`, `PodiumCup.tsx`) | Drawn for the project | own work, CC0-1.0 |
| Colour interface glyphs (`frontend/src/components/ui/glyphs/glyphArt.tsx`) | Drawn for the project in code (inline SVG): menu entries, puzzle modes, School cards; no third-party icon set or artwork | own work, CC0-1.0 |

Removed: `Move.mp3`, `Capture.mp3`, `GenericNotify.mp3` (lichess sounds that its COPYING.md classes as non-free) and
`wood-grain.png` (origin unknown).

## External services

| What | Author | Terms | Note |
|---|---|---|---|
| Endgame tablebases — open API of [lichess](https://tablebase.lichess.ovh) (`TABLEBASE_URL`) | lichess.org (lila-tablebase server; Syzygy and other tables) | Open service | Development only: a single position (FEN) is sent to the server, with no player data. In production — our own tablebase server (owner decision, DEPLOY). |
| Import of a player's games (task 24.1): open API of [lichess](https://lichess.org/api) (`GAME_IMPORT_LICHESS_URL`, `/api/games/user/{username}`) and Published-Data API of [chess.com](https://www.chess.com/news/view/published-data-api) (`GAME_IMPORT_CHESSCOM_URL`, `/pub/player/{username}/games/…`) | lichess.org; Chess.com | Open APIs without a key; the player makes the request for their own games | Only the username entered by the player is sent to the site; the client identifies itself with the generic name `regence-game-import`, with no login or tokens. One request to a site at a time; a 429 response pauses that site for 60 s. Moves and game headers are stored without comments or third-party evaluations (`imported_games`). |

## Data

| What | Source | Status |
|---|---|---|
| Archive of historical games | PGN collections of pgnmentor.com (`src/db/seed.py`), downloader `scripts/chessgames_downloader.py` | A record of a game's moves is a fact and is not protected by copyright. The terms of the source sites and the rights to the selection as a database have not been checked — see "Open questions". |
| Puzzles (`data/puzzles/lichess_subset.csv.gz`, `lichess_themes_extra.csv.gz`; on the server also the full database loaded by `scripts/import_lichess_puzzles.py`, task 54.2) | A selection from the open [lichess puzzle database](https://database.lichess.org/#puzzles) by `scripts/dev/build_puzzle_subset.py` (`ATTRIBUTION.md#puzzles`); the full dump filtered by the quality floor `puzzle_import.meets_quality` | CC0-1.0 (public domain); credited here although CC0 does not require it |
| Puzzle books (`data/puzzles/books.csv.gz`, task 48.45) | Positions from S. B. Gubnitsky's printed course "A Complete Chess Course. 64 Lessons", extracted by the project owner and built by `scripts/dev/build_book_puzzles.py` (the source PGN is not in the repository) | Positions from real games (facts) and problems composed before 1926 (public domain) are taken as they are. The other positions - the course author's own exercises and later problems - are **not** under a free licence: by the owner's decision of 30.12.2026 (`docs/owner-decisions/README.md`, section 29, an exception to the free-licence rule) they are adapted - colours swapped and the board mirrored, the solution mapped the same way. No text, numbering or order of the book is used. Adapting does not grant a licence; the owner accepts that risk. |
| Endgame technique puzzles (`data/puzzles/endgame_generated.csv.gz`) | Own positions built by `scripts/dev/build_endgame_puzzles.py`; the correctness of the only move was verified against the open lichess endgame tablebase API (Syzygy tables) | A position and its tablebase result are facts; the selection and tagging are our own. Only positions (FEN) were sent to the tablebase server. |
| Position evaluations (the server's `EVAL_STORE_PATH` file, task 54.3) | The open [lichess evaluation database](https://database.lichess.org/#evals), built into a compact file by `scripts/build_eval_store.py` (deepest search, first line: evaluation and best move) | CC0-1.0 (public domain); credited here although CC0 does not require it |
| What people play in the opening explorer (the server's `PEOPLE_STATS_PATH` file, task 54.6) | The open [lichess game database](https://database.lichess.org/#standard_games) (rated standard games), counted by `scripts/measure_people_stats.py --build` into "position, move, rating band, speed: games and results" - no game is stored | CC0-1.0 (public domain); credited here although CC0 does not require it |
| Openings table (`src/services/data/openings.tsv`) | [lichess-org/chess-openings](https://github.com/lichess-org/chess-openings) — ECO codes and names; converted by `scripts/build_openings.py` (position instead of moves); the Ukrainian names (`frontend/src/content/openingNamesUk.json`) are the project's own translation of them | CC0-1.0 (the repository licence was checked on 15.11.2026; the table was refreshed against it on 27.12.2026 without changes). |
| Common passwords refused for a new password (`data/security/common_passwords.txt`, task 41.30) | [SecLists](https://github.com/danielmiessler/SecLists) by Daniel Miessler and contributors: `Passwords/Common-Credentials/10k-most-common.txt` and `xato-net-10-million-passwords-100000.txt`, filtered to 8+ ASCII characters and lowercased; plus a few chess and site words | MIT licence (checked 06.12.2026). A list of strings used only to refuse them; nothing is sent anywhere. |
| Bot opening books (`src/services/bots/books/*.json`) | Built by `scripts/build_opening_books.py` from the same games | Move statistics, own processing. |
| How people spend their clock (`src/services/bots/time_use.json`, task 39.134) | Counted by `scripts/build_time_use.py` from the [Lichess open database](https://database.lichess.org/) of rated standard games (the head of the November 2026 dump) | CC0-1.0. Only counts and quantiles are kept: no game, move list or player name. |
| Studies of the endgame trainer (`frontend/src/content/endgames.json`: `study_*`, task 27.9) | F. Saavedra's position (1895, from the Barbier game) and R. Reti's study (Ostrauer Morgenzeitung, 1921); J. Kling and B. Horwitz's rook defence (shown in the Wikipedia article on J. Kling; their *Chess Studies*, 1851); A. Troitzky (1909); N. Grigoriev (3rd prize, Shakhmat, 1928; 1930; two of 1936). Positions as printed in the Wikipedia articles on the composers and on the endgame study. The composers died in 1922, 1929, 1876, 1885, 1942 and 1938 | A position is a fact; the explanation texts are our own, verification is by endgame tablebases. |
| Library collection "Masters' games" and the masters' opening books 21.5 (`src/services/bots/books/*.json`) | Player files from pgnmentor.com (Chigorin, Tarrasch, Pillsbury, Marshall, Nimzowitsch, Reti, Tartakower, Botvinnik, Tal, Petrosian), loaded by `scripts/import_library.py` | Game moves are facts; the source site's terms — see "Open questions", as for the archive of historical games. |
| Game library (`library_*`, tasks 27.1–27.3) | Collections and databases of the project owner: PGN files he gathered and teaching databases from his library; loaded by `scripts/import_library.py` (and `scripts/cbh_to_pgn.py`), not included in the repository | Only headers and the main line are facts; comments, variations and exercises from published editions are not taken. The "Beautiful games" and opening repertoire collections were compiled by the owner. |

## Software libraries

Full lists — `uv.lock` and `frontend/package.json`. Main ones: FastAPI, SQLAlchemy, Pydantic, Celery,
redis-py (MIT / BSD), NetworkX (BSD-3-Clause, the Swiss pairing matching); React, React Router, Tailwind CSS, Recharts, date-fns (MIT); lucide (ISC); chess.js
(BSD-2-Clause); **python-chess (GPL-3.0)**. Interface font: Inter by Rasmus Andersson, bundled from
`@fontsource-variable/inter` (SIL Open Font License 1.1). Heading faces of the style skins (task 48.21; the font files
download only when a page shows their skin or the skin previews), all under the SIL Open Font License 1.1 and bundled from
`@fontsource-variable/*`: Playfair Display by Claus Eggers Sørensen (Art Deco, Royal velvet), Jost by Owen Earl
(Bauhaus), Nunito by Vernon Adams, Cyreal and Jacques Le Bailly (Nordic), Lora by Cyreal (Ink and vermilion), Cormorant
Garamond by Christian Thalmann (Illuminated manuscript), JetBrains Mono by JetBrains (Terminal).

Information on the binary format of teaching databases (move encoding tables) for `src/services/cbh_reader.py` was
taken from the open converter [cbh2pgn](https://github.com/asdfjkl/cbh2pgn) — © 2022 Dominik Klein, MIT licence. The
module code is our own; it is a development tool and is not used in the product.

## Open questions

* **python-chess — GPL-3.0.** As long as the server runs as a network service and its code is not handed to
  anyone, GPL-3.0 creates no obligations. If the server code is distributed (including as a closed product), it must
  be distributed under GPL-3.0.
* **The `LICENSE` file** — a draft proprietary licence was added on 23.11.2026 (the section "Third-party software notices" below — third-party
  components); the owner's decision (proprietary or AGPL-3.0, private repository) — `docs/owner-decisions/README.md#1518-юридичне-обґрунтування-рішень`.
* **PGN sources** (terms checked on 23.11.2026 — `docs/owner-decisions/README.md#18-джерела-pgn-що-можна-використовувати`: pgnmentor.com has no licence,
  chessgames.com is closed). Before a public launch it is worth switching to a collection with explicit permission to
  use it, or checking the terms of pgnmentor.com and chessgames.com.

Closed: the external avatar service (DiceBear) was removed in task 18.4 — avatars now come from our own set, and
the player's name is not sent to a third-party service.

## Third-party software notices

(Merged from the former `THIRD_PARTY_NOTICES.md` on 02.12.2026.)

Full lists: `uv.lock` (server) and `frontend/package-lock.json` (client); sources, data and images —
`ATTRIBUTION.md`. Checked 23.11.2026 with `importlib.metadata` and `package-lock.json`.

### Components under copyleft or weak-copyleft licences

| Component | Licence | Where used | What it means for us |
|---|---|---|---|
| `chess` / `python-chess` | GPL-3.0-or-later | server (move rules, PGN, tablebases) | GPL obliges to offer the source only when the program is **distributed**. The server runs on our own host and is not given to anyone. If server code, a Docker image or an archive is ever handed to others, GPL-3.0 applies to that distribution. |
| Stockfish | GPL-3.0 | server, separate process | Same. If a binary or image containing it is distributed, include the GPL text and the source (or a written offer): https://github.com/official-stockfish/Stockfish |
| `certifi`, `pathspec` | MPL-2.0 | server dependencies | Permits closed use; only changes to the MPL files themselves must be shared. |

The browser bundle has **no** GPL, LGPL or MPL dependencies (all runtime packages are MIT, ISC, BSD or Apache-2.0),
so nothing under GPL is sent to players' browsers. Re-check with `npm ls --omit=dev` and the lock file whenever a
client dependency is added.

### Permissive components

Everything else is MIT, BSD, ISC, Apache-2.0, PSF or similar: FastAPI, SQLAlchemy, Pydantic, Celery, redis-py, NetworkX,
React, React Router, Tailwind CSS, Recharts, date-fns, lucide (ISC), chess.js (BSD-2-Clause), and others. Their licence
texts are shipped with the packages. Keep their copyright notices when redistributing.

### Data and design assets

See `ATTRIBUTION.md`: lichess opening names (CC0), endgame tables (facts), champion portraits (public domain / CC0),
fonts and piece sets with their licences.

---

<!-- Was data/puzzles/README.md until 03.12.2026 -->
## Puzzles

`lichess_subset.csv.gz` - a selection from the open lichess puzzle database (https://database.lichess.org/#puzzles),
licence **CC0** (public domain). Selection: `scripts/dev/build_puzzle_subset.py` - stable rating
(deviation <= 80), popularity >= 85, at least 300 plays; rating 600-2600 evenly across buckets of 100 points
and a quota for each tag that the theme registry maps to its own theme.

Columns: `PuzzleId, FEN, Moves, Rating, RatingDeviation, Popularity, NbPlays, Themes` - as in the source database:
FEN is the position before the opponent's move, the first move in `Moves` is the opponent's move, then the solution and replies alternate.

`lichess_themes_extra.csv.gz` - a supplement from the same database (CC0) for themes without lichess tags (task 27.8): themes are counted
by the recognisers in `src/services/theme_detectors.py` and the mate classifier, the quota is the shortfall of a theme to the tier minimum in
the main selection. Build: `uv run --with zstandard python -m scripts.dev.build_theme_extra <database.csv.zst>`.
The same file also holds "save the game" puzzles (27.11): the solver is at least 3 points down and saves the game with
a perpetual check or a stalemate, and Stockfish confirms the first move is the only one that keeps the balance.
They are appended (the file's other rows are kept) by
`uv run --with zstandard python -m scripts.dev.build_save_puzzles <database.csv.zst>`; run it after `build_theme_extra`,
which rewrites the file.

`endgame_generated.csv.gz` - our own puzzles on endgame technique (opposition, key squares, outflanking, the rule of the square,
the "wrong" bishop) and on the stalemate defence of a queen against a bishop or rook pawn on the seventh (task 27.9, theme
`save_by_stalemate` for "Save the game"): the open database has almost none. The positions are built by `scripts/dev/build_endgame_puzzles.py` and verified against
endgame tablebases: a puzzle is taken only if exactly one move is correct. Same format; the theme is the tag
`regence:<registry code>`, the source in the database is `regence` (until 19.11.2026 - `michess`; old records were renamed by a migration). Build (needs network, about an hour):
`uv run python -m scripts.dev.build_endgame_puzzles`.

Loading into the server database: `python -m scripts.import_puzzles` (after migrations; re-running is safe).
