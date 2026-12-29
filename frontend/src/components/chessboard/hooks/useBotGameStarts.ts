// --- FILE: frontend/src/components/chessboard/hooks/useBotGameStarts.ts ---
// How a game with a bot starts from the board page (task 48.13, step 14 - moved out of Chessboard.tsx unchanged): from the
// "New game" window (a historical bot, with the handicap the player chose or a Fischer setup the server draws; a custom
// bot), from the free board's own position, from a ladder pairing the server made, and from the next opponent recommended
// after a finished bot game (chessboard/nextOpponent.ts: by result and measured strength). The games themselves are
// started by useBotGame (startHistoricalBotGame / startCustomBotGame); the Fischer setup comes from GET /chess960/new
// (services/chess960.ts), and an answer that arrives after another game began is dropped (review of task 48.35).

import {useRef} from 'react';
import {useI18n} from '../../../i18n';
import {archetypeOpponent, isArchetypeId} from '../../../config/archetypes';
import type {CustomOpponent} from '../../../config/archetypes';
import type {HistoricalBotId} from '../../../config/champions';
import {chess960Call, newSetupPath} from '../../../services/chess960';
import {showFailure} from '../../../services/failures';
import type {LadderStart} from '../../../services/ladder';
import {STANDARD_START_FEN} from '../boardUtils';
import type {ColorPref} from '../boardUtils';
import {nextOpponent, opponentPool, recommendationLabel} from '../nextOpponent';
import {botGameOdds} from '../odds';
import type {OddsChoice} from '../odds';
import {newRules} from '../rules';
import {status} from '../status';
import type {GameVariant} from '../VariantPicker';
import type {BotDirectory} from './useBotDirectory';
import {ladderOutcomeMessage} from './useBotGame';
import type {UseBotGameOptions, UseBotGameResult} from './useBotGame';

export interface BotGameStartsInput {
    game: UseBotGameOptions['game'];
    /** A game (one's own, watched or correspondence) is on the board: the board is not a free one. */
    gameOnBoard: boolean;
    /** One's own game is in progress or a game is being watched: a Fischer setup that arrives then is dropped. */
    gameRunning: boolean;
    activeBot: UseBotGameOptions['activeBot'];
    gameOverResult: string | null;
    myColor: 'white' | 'black';
    /** A ladder or tournament game: no recommendation after it (the next opponent is not the player's choice). */
    isRatedBotGame: boolean;
    botCatalog: BotDirectory['botCatalog'];
    measuredBotRatings: BotDirectory['measuredBotRatings'];
    botVariant: GameVariant;
    botSetupNumber: string;
    oddsChoice: OddsChoice;
    /** The player chose to play the bot from the free board's position. */
    startFromPosition: boolean;
    startHistoricalBotGame: UseBotGameResult['startHistoricalBotGame'];
    startCustomBotGame: UseBotGameResult['startCustomBotGame'];
    customArchetypeId: UseBotGameResult['customArchetypeId'];
    botProfileFor: UseBotGameResult['botProfileFor'];
    setActiveOdds: (odds: OddsChoice | null) => void;
    setDrawOfferStatus: UseBotGameOptions['setDrawOfferStatus'];
}

export interface BotGameStarts {
    /** No game on the board: the free board. */
    isSandbox: boolean;
    /** The free board holds a position other than the start and not final: a bot game can start from it. */
    canStartFromPosition: boolean;
    handleStartBotGame: (botId: HistoricalBotId, colorPref: ColorPref) => void;
    handleStartCustomGame: (opponent: CustomOpponent, colorPref: ColorPref) => void;
    handleLadderStart: (start: LadderStart) => void;
    /** The label of the recommended next opponent after a finished bot game; null - none. */
    recommendation: ReturnType<typeof recommendationLabel> | null;
    handlePlayRecommended: () => void;
}

export function useBotGameStarts({
    game, gameOnBoard, gameRunning, activeBot, gameOverResult, myColor, isRatedBotGame, botCatalog, measuredBotRatings,
    botVariant, botSetupNumber, oddsChoice, startFromPosition, startHistoricalBotGame, startCustomBotGame,
    customArchetypeId, botProfileFor, setActiveOdds, setDrawOfferStatus,
}: BotGameStartsInput): BotGameStarts {
    const {t} = useI18n();
    // The same, read by an answer that arrives later (the Fischer setup request); and whether that request is on its way.
    const gameRunningNow = useRef(false);
    gameRunningNow.current = gameRunning;
    const fischerSetupPending = useRef(false);

    // Result of a bot game: the next opponent by result and strength (measured, if available).
    const recommendedOpponent = activeBot && gameOverResult && !isRatedBotGame
        ? nextOpponent(
            opponentPool(measuredBotRatings, botCatalog?.archetypes ?? []),
            activeBot === 'custom' ? (customArchetypeId() ?? 'custom') : activeBot,
            botProfileFor(activeBot).rating, gameOverResult, myColor,
        )
        : null;
    const recommendation = recommendedOpponent
        ? recommendationLabel(recommendedOpponent, (id) => t(`archetypes.${id}.name`))
        : null;
    const handlePlayRecommended = () => {
        if (!recommendedOpponent) return;
        if (recommendedOpponent.kind === 'historical') {
            startHistoricalBotGame(recommendedOpponent.id as HistoricalBotId, 'random', null);
            return;
        }
        const archetype = botCatalog?.archetypes.find((a) => a.id === recommendedOpponent.id);
        if (archetype) {
            startCustomBotGame(archetypeOpponent(archetype.id, archetype.config), 'random', null);
        }
    };

    // A free board with a position different from the starting one and not final: one can play a bot from it.
    const isSandbox = !gameOnBoard;
    const sandboxFen = game.fen();
    const canStartFromPosition = isSandbox && sandboxFen !== STANDARD_START_FEN && !game.isGameOver();

    // The position a bot game starts from: the free board's own one when the player chose it, else the ordinary setup (null).
    const botStartFen = canStartFromPosition && startFromPosition ? sandboxFen : null;

    const handleStartBotGame = (botId: HistoricalBotId, colorPref: ColorPref) => {
        if (botVariant === 'chess960') {
            // A Fischer game: the server draws the setup (GET /chess960/new, X-FEN); the board keeps it in Shredder-FEN, which
            // the bot routes read as a Fischer position. No odds and no custom position: the setup is the start.
            // One setup request at a time; an answer that comes after another game began (a match found meanwhile) is
            // dropped rather than replacing that game (review of task 48.35).
            if (fischerSetupPending.current) return;
            fischerSetupPending.current = true;
            setActiveOdds(null);
            chess960Call(newSetupPath(botSetupNumber))
                .then((setup) => {
                    if (!gameRunningNow.current) startHistoricalBotGame(botId, colorPref, newRules(true, setup.fen).fen());
                })
                .catch(showFailure())
                .finally(() => { fischerSetupPending.current = false; });
            return;
        }
        const odds = botGameOdds(oddsChoice, botStartFen !== null);
        setActiveOdds(odds);
        startHistoricalBotGame(botId, colorPref, botStartFen, odds ? {odds} : {});
    };

    const handleStartCustomGame = (opponent: CustomOpponent, colorPref: ColorPref) => {
        setActiveOdds(null);
        startCustomBotGame(opponent, colorPref, botStartFen);
    };

    // A ladder game is always from the ordinary setup and against an opponent chosen by the server.
    const handleLadderStart = ({opponent, color, forfeited, session_id}: LadderStart) => {
        // The game's session id goes with it (task 39.158): "Cancel" names the game, so it never cancels another tab's.
        const options = {ladder: true, ladderSessionId: session_id ?? null};
        if (opponent.kind === 'historical' && opponent.bot_id) {
            startHistoricalBotGame(opponent.bot_id as HistoricalBotId, color, null, options);
        } else if (opponent.config && isArchetypeId(opponent.id)) {
            // A ladder opponent is an archetype: the name and description in the player's language, in the archive by the archetype key.
            startCustomBotGame(archetypeOpponent(opponent.id, opponent.config), color, null, options);
        }
        if (forfeited) setDrawOfferStatus(status('ladder.forfeited', {message: ladderOutcomeMessage(forfeited)}));
    };

    return {
        isSandbox, canStartFromPosition, handleStartBotGame, handleStartCustomGame, handleLadderStart, recommendation,
        handlePlayRecommended,
    };
}
