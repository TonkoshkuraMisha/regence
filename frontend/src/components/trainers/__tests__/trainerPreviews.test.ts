// --- FILE: frontend/src/components/trainers/__tests__/trainerPreviews.test.ts ---
// The drills' groups and previews of the trainers list (task 48.31, step 7): every drill is in one group; a preview is a
// position of the drill's own kind, drawn with the marks the drill's board shows, the same for the same seed; the drills
// built from the master games get a preview from every game of the collection; a drill without a position, a game that
// did not load or a generator that finds nothing leaves the drill's emblem.

import {describe, expect, it} from 'vitest';
import {Chess} from 'chess.js';
import {TRAINER_IDS} from '../../../services/trainers';
import type {TrainerId} from '../../../services/trainers';
import {CLASSIC_IDS, loadAllClassics} from '../../../content/classics';
import type {ClassicGame} from '../../../content/classics';
import {forkLevel, pathLevel} from '../../../trainers/vision';
import {newGame} from '../../../trainers/tail';
import {coordQuestion} from '../../../trainers/coordinates';
import {blindTask} from '../../../trainers/blindPuzzles';
import {cardPicture, needsGame, PREVIEW_LEVEL, TRAINER_GROUPS, TRAINER_PREVIEWS} from '../trainerPreviews';
import type {TrainerPreview} from '../trainerPreviews';

const SEEDS = Array.from({length: 25}, (_, i) => i * 7919 + 3);
const SQUARE = /^[a-h][1-8]$/;
/** Seven drills over every game of the collection replay each game: a few seconds here, more on a busy CI runner. */
const ALL_GAMES_TIMEOUT_MS = 30_000;

/** A preview the mini diagram draws: a legal position, or a well-formed placement where the drill's board has no kings. */
function drawable(preview: TrainerPreview): boolean {
    try {
        new Chess(preview.fen, {skipValidation: preview.marks?.kingless === true});
    } catch {
        return false;
    }
    if (!preview.marks?.kingless) return true;
    const ranks = preview.fen.split(' ')[0].split('/');
    return ranks.length === 8 && ranks.every((rank) => [...rank].reduce((n, c) => n + (/\d/.test(c) ? Number(c) : 1), 0) === 8);
}

/** The preview of a drill for a seed, or a failure naming the drill. */
function previewOf(id: TrainerId, seed: number, game: ClassicGame | null = null): TrainerPreview {
    const picture = cardPicture(id, seed, game);
    if (picture.kind !== 'diagram') throw new Error(`${id} gave no preview for seed ${seed}${game ? ` and ${game.id}` : ''}`);
    return picture.preview;
}

const generated = TRAINER_IDS.filter((id) => TRAINER_PREVIEWS[id].kind === 'generated');
const fromGames = TRAINER_IDS.filter((id) => needsGame(id));
const emblems = TRAINER_IDS.filter((id) => TRAINER_PREVIEWS[id].kind === 'emblem');

describe('drill groups', () => {
    it('every drill is in exactly one group, and every drill has a preview rule', () => {
        const grouped = TRAINER_GROUPS.flatMap((group) => [...group.trainers]);
        expect([...grouped].sort()).toEqual([...TRAINER_IDS].sort());
        expect(new Set(grouped).size).toBe(grouped.length);
        expect(Object.keys(TRAINER_PREVIEWS).sort()).toEqual([...TRAINER_IDS].sort());
    });

    it('only the drills without a board to show stand without a preview', () => {
        // The colour of a square is asked without a board; placement and the tour start on small boards; the structure,
        // plan and miniature quizzes would need a library query on every visit (see trainerPreviews.ts).
        expect([...emblems].sort()).toEqual(['board_placement', 'coord_color', 'knight_tour', 'miniatures', 'plan_quiz', 'structure_quiz']);
    });
});

describe('generated previews', () => {
    it.each(generated)('%s: a drawable position for every seed, the same for the same seed', (id) => {
        for (const seed of SEEDS) {
            const preview = previewOf(id, seed);
            expect(drawable(preview), `${id} seed ${seed}: ${preview.fen}`).toBe(true);
            expect(previewOf(id, seed)).toEqual(preview);
            const marks = preview.marks;
            for (const square of [...(marks?.highlights ?? []), ...(marks?.dots ?? []), ...(marks?.stars ?? [])]) expect(square).toMatch(SQUARE);
        }
    });

    it('the marks are the ones the drill\'s own board shows', () => {
        const seed = SEEDS[3];
        expect(previewOf('quiet_path', seed).marks?.stars).toEqual([pathLevel('quiet', PREVIEW_LEVEL, seed).target]);
        expect(previewOf('knight_route', seed).marks?.stars).toEqual([pathLevel('knight', PREVIEW_LEVEL, seed).target]);
        expect(previewOf('double_strike', seed).marks?.highlights).toEqual([forkLevel(PREVIEW_LEVEL, seed).knight]);
        expect(previewOf('tail', seed).marks).toEqual({kingless: true, highlights: [newGame(PREVIEW_LEVEL, seed).head]});
        // "Name the square" and "Diagonals" dot the square asked about, as the coordinate board does; "Find the square"
        // names it in words only.
        expect(previewOf('coord_name', seed).marks).toEqual({kingless: true, dots: [coordQuestion('coord_name', seed, 0).square]});
        expect(previewOf('coord_diagonal', seed).marks).toEqual({kingless: true, dots: [coordQuestion('coord_diagonal', seed, 0).square]});
        expect(previewOf('coord_find', seed).marks).toEqual({kingless: true, dots: []});
        // A lone knight or king has no kings around it; the square rule's board has both.
        const distance = previewOf('calc_distance', seed);
        expect(distance.marks?.kingless).toBe(true);
        expect(distance.marks?.highlights).toHaveLength(1);
        expect(previewOf('calc_square', seed).marks?.highlights?.[0]).toMatch(/^[a-h]8$/);
    });

    it('a plan position is shown from the side to move', () => {
        for (const seed of SEEDS) {
            const preview = previewOf('position_plan', seed);
            expect(preview.orientation).toBe(preview.fen.split(' ')[1] === 'b' ? 'black' : 'white');
        }
    });
});

describe('previews from the master games', () => {
    it('every game of the collection gives every such drill a drawable preview', async () => {
        const games = await loadAllClassics();
        expect(games).toHaveLength(CLASSIC_IDS.length);
        for (const game of games) {
            for (const id of fromGames) {
                const preview = previewOf(id, SEEDS[0], game);
                expect(drawable(preview), `${id} from ${game.id}`).toBe(true);
            }
        }
    }, ALL_GAMES_TIMEOUT_MS);

    it('a blindfold position is shown from the side that moves, as the drill shows it', async () => {
        const [game] = await loadAllClassics();
        const task = blindTask([game], PREVIEW_LEVEL, SEEDS[1], 0)!;
        expect(previewOf('blind_move', SEEDS[1], game)).toEqual({fen: task.startFen, orientation: task.side});
    });

    it('waits while the game loads and keeps the emblem when it does not', () => {
        expect(cardPicture('calc_checks', SEEDS[0], undefined)).toEqual({kind: 'pending'});
        expect(cardPicture('calc_checks', SEEDS[0], null)).toEqual({kind: 'emblem', emblem: TRAINER_PREVIEWS.calc_checks.emblem});
        // A game too short for any position gives nothing to show either.
        const empty = {id: 'empty', moves: [], evals: [], stops: []} as unknown as ClassicGame;
        expect(cardPicture('memory_game', SEEDS[0], empty).kind).toBe('emblem');
        // The generated drills do not wait for the game.
        expect(cardPicture('quiet_path', SEEDS[0], undefined).kind).toBe('diagram');
    });
});

describe('emblems', () => {
    it.each(emblems)('%s shows its emblem whatever the game', (id) => {
        const rule = TRAINER_PREVIEWS[id];
        expect(cardPicture(id, SEEDS[0], null)).toEqual({kind: 'emblem', emblem: rule.emblem});
        expect(cardPicture(id, SEEDS[0], undefined)).toEqual({kind: 'emblem', emblem: rule.emblem});
    });
});
