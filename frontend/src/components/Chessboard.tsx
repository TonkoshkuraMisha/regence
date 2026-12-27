// --- FILE: frontend/src/components/Chessboard.tsx ---
// Main board (routes "/" and "/challenge/{code}", entry by an invitation link): a game against a human, a game against a
// bot and free analysis on one board. Here are the position state and markup; the logic is moved into hooks in
// chessboard/hooks/: useGameSocket (human game events and the lobby), useBotGame (a bot game), useClock
// (clocks), usePremoves (premoves), useCoachMode (playing with the coach).
// In a game against a human the source of truth is the server: the client shows its own move at once, but takes the position, clocks and result from
// the response (move_made, game_over); a rejected move goes back to its place. The panels around the board are components of the folder
// chessboard/.
//
// The board mode is determined by three values: gameId (one's own game against a human), activeBot (a bot game),
// spectatingGameId (watching someone else's game); if all three are empty, it is the free board. A guest (task 23.7) plays
// bots (historical and the workshop), the free board and the coach; a note offers sign-in, and games against people, the
// ladder, accepting a challenge and watching ask for sign-in (GuestNotice, services/signInRequest.ts). The player's data is GET /profile/me, the bot catalog is GET /bots/catalog. Appearance and
// board size are remembered in localStorage (regence_board_theme, regence_piece_set, regence_board_size_v2), board
// settings are config/boardPrefs.ts. Other pages start an action here through the route state: tournamentGame
// (a tournament game), guestGame (a master of the past), firstGame (the first game after registration), analyzeFen (a position
// for review with the coach), spectate (watching a game), challenge (a player challenge from the profile).

import {botGameOdds, type OddsChoice} from './chessboard/odds';
import {lazy, Suspense, useState, useEffect, useRef, useCallback} from 'react';
import {setGameInProgress} from '../services/releaseCheck';
import {socialApi} from '../services/social';
import {useLocation, useNavigate, useParams} from 'react-router-dom';
import {isChess960, newRules, rulesForFen} from './chessboard/rules';
import type {GameVariant} from './chessboard/VariantPicker';
import {chess960Call, newSetupPath} from '../services/chess960';
import type {BoardRules} from './chessboard/rules';
import type {Square} from 'chess.js';
import {ListOrdered, MessageSquare, GraduationCap, ScanEye, Swords} from 'lucide-react';
import {Button, SegmentedControl} from './ui';
import {lazyWindow} from './ui/lazyWindow';
import {NewGameDialog, rememberOpponent} from './chessboard/NewGameDialog';
import {useCorrespondenceGame} from './chessboard/hooks/useCorrespondenceGame';
import {rulesOfCorrespondence} from './chessboard/correspondenceGame';
import {OpponentGonePanel} from './chessboard/OpponentGonePanel';
import {drawWouldScoreNothing, earlyDrawMoves} from './chessboard/earlyDraw';
import {GuestNotice} from './GuestNotice';
import {requestSignIn} from '../services/signInRequest';
import {gameSocket} from '../services/gameSocket';
import {moveMessage} from '../services/wsProtocol';
import {useBoardLook} from '../hooks/useBoardLook';
import {useEscapeKey} from '../hooks/useEscapeKey';
import {useSoundToggle} from '../hooks/useSoundToggle';
import {soundEngine, resolveMoveSound} from '../services/soundEngine';
import type {SoundEventType} from '../services/soundEngine';
import {
    BOARD_THEMES,
    lastMoveColor,
    boardThemeOf,
    pieceSetOf,
} from '../config/boardAppearance';
import {BoardTextureLayer} from './chessboard/BoardTextureLayer';
import type {BoardTheme} from '../config/boardAppearance';
import {HISTORICAL_BOTS} from '../config/champions';
import type {BotOpponentId, HistoricalBotId, HistoricalBotProfile} from '../config/champions';
import {controlFields, controlMs, TIME_CONTROLS} from '../config/timeControls';
import {botClockStarted} from '../services/botGameSnapshot';
import {abortMyGame} from '../services/tournaments';
import {ContinueTournaments, TournamentGameBar} from './tournaments/TournamentGameBar';
import {pickFirstOpponent} from '../services/onboarding';
import type {TimeControlOption, TimeControlGroup} from '../config/timeControls';
import {
    BOARD_WINDOW_MARGIN_PX, boardAxes, calculateMaterialBalance, drawnBoardPx, windowWidth, colorLetter, customStartFen, FILES,
    finishedPositionResult, getDefaultBoardSize, getMaxViewportBoardSize, isDarkSquare, isPromotionMove,
    MAX_BOARD_SIZE, MIN_BOARD_SIZE, moveTargets, otherColor, pairHalfMoves, RANKS, STANDARD_START_FEN,
    takeBackPosition, tryMove, turnColor, validateFen, WIDE_LAYOUT_QUERY, winFor,
} from './chessboard/boardUtils';
import type {ColorPref, PromotionPiece} from './chessboard/boardUtils';
import type {GamePlayer, PendingPromotion} from './chessboard/types';
import {useClock} from './chessboard/hooks/useClock';
import {usePremoves} from './chessboard/hooks/usePremoves';
import {useBotGame} from './chessboard/hooks/useBotGame';
import {useOwnProfile} from './chessboard/hooks/useOwnProfile';
import {canAskCoach, useCoachMode} from './chessboard/hooks/useCoachMode';
import {CoachPanel} from './chessboard/CoachPanel';
import {CoachArrowsOverlay} from './chessboard/CoachArrowsOverlay';
import {AnnotationsOverlay, useBoardAnnotations} from './chessboard/annotations';
import {coachArrows, coachHighlights} from '../services/coach';
import {preloadXrayOverlay, XrayOverlay} from './xray/lazyXrayOverlay';
import {XrayPanel} from './xray/XrayPanel';
import {useXraySettings} from './xray/useXraySettings';
import {GameSummaryPanel, preloadCoachCards} from './chessboard/GameSummaryPanel';
import {resultOutcome} from '../services/gameSummary';
import type {GameOutcome} from '../services/gameSummary';
import {slideOffset, useOpponentMoveAnimation} from './chessboard/hooks/useOpponentMoveAnimation';
import {useNewGameWindow} from './chessboard/hooks/useNewGameWindow';
import {useBlindfoldGame} from './chessboard/hooks/useBlindfoldGame';
import {useBotGameSnapshot} from './chessboard/hooks/useBotGameSnapshot';
import {useShownMoveInList} from './chessboard/hooks/useShownMoveInList';
import {useGameSocket} from './chessboard/hooks/useGameSocket';
import {availableSideTabs, useSideTabs, xrayAllowed} from './chessboard/hooks/useSideTabs';
import type {SideTab} from './chessboard/hooks/useSideTabs';
import {useBoardHeightFit} from './chessboard/hooks/useBoardHeightFit';
import {useBoardMoveNavigation} from './chessboard/hooks/useBoardMoveNavigation';
import {useTournamentGameStart} from './chessboard/hooks/useTournamentGameStart';
import {useDirectChallenge} from './chessboard/hooks/useDirectChallenge';
import {ChallengeDialog} from './chessboard/ChallengeDialog';
import {useOwnLobbyChallenge} from './chessboard/hooks/useOwnLobbyChallenge';
import {NOT_NOW, useRouteIntent} from './chessboard/hooks/useRouteIntent';
import {usePieceDrag, type PieceDrag} from './chessboard/hooks/usePieceDrag';
import {useLiveGameQuestion} from './chessboard/hooks/useLiveGameQuestion';
import {nextOpponent, opponentPool, recommendationLabel} from './chessboard/nextOpponent';
import {squareMarks} from './chessboard/squareMarks';
import {mayMoveNow, mayPickUp, squareClickAction} from './chessboard/squareClick';
import {shownPosition} from './chessboard/viewNavigation';
import {canBerserkNow} from './chessboard/berserk';
import {PieceImage} from './chessboard/PieceImage';
import {PremoveBar} from './chessboard/PremoveBar';
import {BotPausedOverlay} from './chessboard/BotPausedOverlay';
import {DragGhost} from './chessboard/DragGhost';
import {BotOpponentNote} from './chessboard/BotOpponentNote';
import {BoardStatusBanner} from './chessboard/BoardStatusBanner';
import {SquareCoordinates} from './chessboard/SquareCoordinates';
import {ownRatingLine, sideRatingChange} from './chessboard/gameEvents';
import type {RatingChange} from './chessboard/gameEvents';
import {useTimeControlChoice} from './chessboard/hooks/useTimeControlChoice';
import {useSessionScore} from './chessboard/hooks/useSessionScore';
import {useArenaGameView} from './chessboard/hooks/useArenaGameView';
import {PromotionDialog} from './chessboard/PromotionDialog';
import {MoveList} from './chessboard/MoveList';
import {boardRouteIntent, startsBotGame} from './chessboard/routeIntent';
import {useClickOutside} from '../hooks/useClickOutside';
import {BoardNavigationControls} from './chessboard/BoardNavigationControls';
import {GameChatPanel} from './chessboard/GameChatPanel';
import {PlayerInfoBar} from './chessboard/PlayerInfoBar';
import {GameControlsPanel, type RematchStatus} from './chessboard/GameControlsPanel';
import {GameHallHeader} from './chessboard/GameHallHeader';
import {TimeControlPicker} from './chessboard/TimeControlPicker';
import {OwnChallengeCard} from './chessboard/OwnChallengeCard';
import {MatchmakingPanel, PvpGameStatus} from './chessboard/MatchmakingPanel';
import {HistoricalBotsPanel} from './chessboard/HistoricalBotsPanel';
import {BotsChooser, type BotsView} from './chessboard/BotsChooser';
import type {LadderStart} from '../services/ladder';
import {ladderApi} from '../services/ladder';
import {ladderOutcomeMessage, switchSidesAllowed} from './chessboard/hooks/useBotGame';
import {botGameOverStatus, renderStatus, status} from './chessboard/status';
import type {GameStatus} from './chessboard/status';
import {useI18n} from '../i18n';
import {archetypeOpponent, isArchetypeId} from '../config/archetypes';
import type {CustomOpponent} from '../config/archetypes';
import {LobbyPanel} from './chessboard/LobbyPanel';
import {AppearancePickerDropdown} from './chessboard/AppearancePickerDropdown';
import {ConnectionBadge} from './chessboard/ConnectionBadge';
import {fetchBotCatalog} from '../services/botCatalog';
import {useBoardSize} from './chessboard/hooks/useBoardSize';
import {useBotDirectory} from './chessboard/hooks/useBotDirectory';
import {getToken} from '../services/authToken';
import {orderCaptured, quickMoveFrom, useBoardPrefs} from '../config/boardPrefs';
import {LastMoveArrow} from './chessboard/LastMoveArrow';
import {BlindfoldLevelPicker, BlindfoldPanel} from './chessboard/BlindfoldPanel';
import {parseMoveInput, visibleSquares} from '../config/blindfold';
import {squareLabel} from '../services/a11y/speech';
import {useBoardKeyboard} from './chessboard/hooks/useBoardKeyboard';
import type {Translate} from '../services/a11y/speech';
import {MoveAnnouncer, PositionWords} from './chessboard/BoardSpeech';
import {useMediaQuery} from './chessboard/hooks/useMediaQuery';
import {showFailure} from '../services/failures';
import {confirmAction} from '../services/confirm';
import {moveUci} from '../services/uci';
import {squareGridIn} from './ui/boardGeometry';
import {useDevicePixelRatio} from '../hooks/useDevicePixelRatio';

/** The sound of a finished game's outcome for the player (services/gameSummary.ts, resultOutcome). */
const OUTCOME_SOUNDS: Record<GameOutcome | 'none', SoundEventType> = {none: 'decline', draw: 'draw', win: 'victory', loss: 'defeat'};

// The opponent workshop draws radar charts (recharts): a separate chunk, loaded when the workshop is opened (task 36.6).
const PersonalityWorkshop = lazy(() => import('./chessboard/PersonalityWorkshop').then((m) => ({default: m.PersonalityWorkshop})));
// The club ladder shows only on its own view of the New game window: a chunk of its own (task 48.35), which made room in
// the board's first load for the Fischer rules every game may need at once.
const LadderPanel = lazy(() => import('./chessboard/LadderPanel').then((m) => ({default: m.LadderPanel})));
// The free board's tools show once the board tools are opened: a chunk of their own too (task 48.35).
const SandboxTools = lazy(() => import('./chessboard/SandboxTools').then((m) => ({default: m.SandboxTools})));
// A correspondence game's controls and card and a simul's boards (task 48.36): chunks of their own, read only when such a
// game is on the board.
const CorrespondenceControls = lazy(() => import('./chessboard/CorrespondenceControls').then((m) => ({default: m.CorrespondenceControls})));
const CorrespondenceSide = lazy(() => import('./chessboard/CorrespondenceSide').then((m) => ({default: m.CorrespondenceSide})));
const SimulBoards = lazy(() => import('./chessboard/SimulBoards').then((m) => ({default: m.SimulBoards})));
// The hall's activity calendar waits for its own data anyway: its code comes in a chunk of its own too (task 48.36).
const ActivityCalendar = lazy(() => import('./profile/ActivityCalendar').then((m) => ({default: m.ActivityCalendar})));
// The tournament beside an arena game (owner request 19.12.2026) and the way back to it after the game: one chunk of their
// own, loaded only for an arena game - with the panel shown from the game's start, the button is there by its end.
const ArenaGamePanel = lazy(() => import('./arena/ArenaGamePanel'));
const ArenaReturnButton = lazy(() => import('./arena/ArenaGamePanel').then((m) => ({default: m.ArenaReturnButton})));
// The auxiliary board (task 11.4) opens only by its button in the coach panel: a chunk of its own (task 48.13, step 103),
// so it left the board's first load, which stood 0.8 KB under its budget. lazyWindow retries a failed download, and
// "Close" of its failure message closes the board.
const AuxBoard = lazyWindow(() => import('./chessboard/AuxBoard').then((m) => ({default: m.AuxBoard})), 'onClose');

// Re-export for modules that historically import these names from Chessboard (GameViewer, tests).
export {MIN_BOARD_SIZE, MAX_BOARD_SIZE, getMaxViewportBoardSize, getDefaultBoardSize, TIME_CONTROLS};
export type {PromotionPiece, TimeControlOption, TimeControlGroup};

export {BOARD_THEMES, HISTORICAL_BOTS};
export type {BoardTheme, HistoricalBotId, HistoricalBotProfile};


/**
 * Main board with all the panels around it. Owns the game state (position, history, own colour, result) and
 * hands it to the hooks: useGameSocket and useBotGame change the same state, so it lives here.
 */
// A press on a piece that ends on its own square is a tap, not a drag. A phone then also sends a click to that square,
// which would toggle the selection the press has just made (production 06.12.2026: on a phone a piece could not be
// selected by a tap, only dragged). The click that follows such a tap within this time is skipped.
const TAP_CLICK_WINDOW_MS = 700;

/** The board's own address may carry a correspondence game or a simul board (/correspondence/:id, task 48.36). */
interface ChessboardProps {
    correspondenceId?: number | null;
}

export default function Chessboard({correspondenceId = null}: ChessboardProps = {}) {
    const {t} = useI18n();
    const navigate = useNavigate();
    // Invitation code from the /challenge/{code} address; accepted by useGameSocket.
    const {inviteCode} = useParams<{ inviteCode?: string }>();

    const [lobbyTab, setLobbyTab] = useState<'lobby' | 'live'>('lobby');
    const [showInvitePanel, setShowInvitePanel] = useState(false);
    const [showAppearanceDropdown, setShowAppearanceDropdown] = useState(false);
    // Wide layout (three columns): the player bars stand in the right column beside the board, so the board takes their
    // height (owner decision 29.11, as on lichess); narrower they are above and below the board.
    const barsBeside = useMediaQuery(WIDE_LAYOUT_QUERY);
    // The position tools under the move list ("..."): a position from FEN, reset, the position in words.
    const [boardToolsOpen, setBoardToolsOpen] = useState(false);
    // The sound switch in the controls (hooks/useSoundToggle.ts).
    const sound = useSoundToggle();
    const appearanceDropdownRef = useRef<HTMLDivElement>(null);

    const [spectatingGameId, setSpectatingGameId] = useState<number | null>(null);
    const [inviteColorPref, setInviteColorPref] = useState<ColorPref>('random');
    const [inviteOdds, setInviteOdds] = useState<OddsChoice>({kind: 'none', giver: 'me'});
    const [inviteVariant, setInviteVariant] = useState<GameVariant>('standard');
    // The variant of a new game against a historical bot (task 48.35): Chess960 starts from a random setup of the server's.
    const [botVariant, setBotVariant] = useState<GameVariant>('standard');
    // The Fischer setup number the player typed for a bot game (empty - a random one, services/chess960.newSetupPath).
    const [botSetupNumber, setBotSetupNumber] = useState('');
    // Type of new games (a lobby challenge and an invitation by link) and the type of the game on the board.
    const [ratedChoice, setRatedChoice] = useState<boolean>(true);
    const [isRatedGame, setIsRatedGame] = useState<boolean>(true);
    // A bot game can be started from the position standing on the free board.
    const [startFromPosition, setStartFromPosition] = useState<boolean>(false);

    // Live position of the game (chessboard/rules.ts: chess.js, or the Fischer rules of a 960 game) and its moves in
    // detailed form (history({verbose: true})) change together.
    const [game, setGame] = useState<BoardRules>(() => newRules(false));
    const [history, setHistory] = useState<any[]>([]);
    // Board square with keyboard focus (task 26.3) and the squares themselves, to move focus with the arrows.
    // Which position is on screen: -1 is live, -2 is the start of the game before the first move, otherwise the index of the ply in history
    // after which the position is shown. One can move only on the live position.
    const [viewIndex, setViewIndex] = useState<number>(-1);
    const [selectedSquare, setSelectedSquare] = useState<string | null>(null);
    // The tap that has just selected or released a piece (TAP_CLICK_WINDOW_MS), and whether the press began on an
    // already selected piece - such a tap releases it.
    const tapClickRef = useRef<{ square: string; at: number } | null>(null);
    const pressOnSelectedRef = useRef(false);
    // The board is flipped by the "Flip" button relative to the usual view (one's own colour at the bottom).
    const [isManualFlip, setIsManualFlip] = useState<boolean>(false);

    const [pendingPromotion, setPendingPromotion] = useState<PendingPromotion | null>(null);

    const boardLook = useBoardLook();
    const boardThemeKey = boardLook.themeKey;
    const pieceSetKey = boardLook.pieceSetKey;

    // id of one's own game against a human (comes in match_found); stays after it ends until the player leaves
    // for the lobby. Ref copies (gameIdRef, myColorRef and others below) are read by WebSocket handlers and timers: they need the
    // current value, not the one at subscription time.
    const [gameId, setGameId] = useState<number | null>(null);
    const gameIdRef = useRef<number | null>(null);
    const [myColor, setMyColor] = useState<'white' | 'black'>('white');
    const myColorRef = useRef<'white' | 'black'>('white');
    const [isSearching, setIsSearching] = useState(false);
    // Player: id, name and blitz rating from GET /profile/me (hooks/useOwnProfile.ts).
    const {userId: currentUserId, username: currentUsername, usernameRef: currentUsernameRef,
        rating: currentUserRating} = useOwnProfile();
    // Game state version on the server: it arrives with every snapshot and goes back with the move (make_move) so that the
    // server does not accept a move made from a stale position. Only a ref: a move reads it at the moment it is sent and
    // nothing on screen shows it, so a new version needs no render of its own (task 44.10).
    const stateVersionRef = useRef<number>(0);

    // activeBot lives here (not inside useBotGame) because useClock uses it
    // for isTicking/isParticipant and must be called before useBotGame.
    const [activeBot, setActiveBot] = useState<BotOpponentId | null>(null);
    // What is on the board (task 48.13, step 40), read once instead of at every use: a game with an opponent who moves (one's
    // own against a human or a bot), and any game at all - that one or someone else's being watched. Neither is the free
    // board. The move callbacks with their own dependency lists still read gameId, activeBot and spectatingGameId directly.
    // A correspondence game or a simul board on the board (hooks/useCorrespondenceGame.ts, task 48.36): its moves go to the
    // server over HTTP, it has no clock, and the board takes a move only on the player's turn while no action is on its way.
    // Its player is in an own game against a person (no engine help, no free-board tools, only the own pieces move); one
    // who only watches it is a spectator. Until the first answer the board counts it as the player's own game.
    const correspondence = useCorrespondenceGame(correspondenceId);
    const inCorrespondence = correspondenceId !== null;
    const correspondenceView = correspondence.view;
    const correspondenceMove = correspondence.move;
    const correspondencePlayer = inCorrespondence && correspondenceView?.my_color !== null;
    const correspondenceOver = correspondenceView?.status === 'finished';
    const correspondenceMayMove = Boolean(correspondenceView && correspondenceView.status === 'active'
        && correspondenceView.my_turn && !correspondence.busy);
    // A live game with an opponent who moves - the clock and premoves are theirs alone.
    const liveOpponentGame = Boolean(gameId || activeBot);
    const opponentGame = liveOpponentGame || correspondencePlayer;
    const gameOnBoard = opponentGame || Boolean(spectatingGameId) || inCorrespondence;
    // Bot game pause (friendly only, no ladder or tournament): the clocks stop, the bot does not move, the position is hidden.
    const [botPaused, setBotPaused] = useState(false);
    // A bot game abort on its way to the server (task 39.59): the button does not send it twice (a double click used to
    // show a false error) and the board takes no move until the answer. The ref answers a second click in the same tick.
    const [aborting, setAborting] = useState(false);
    const abortingRef = useRef(false);
    // Bot tab: historical masters, the opponent workshop or the club ladder.
    const [botsView, setBotsView] = useState<BotsView>('historical');

    const timeChoice = useTimeControlChoice();
    const boardContainerRef = useRef<HTMLDivElement>(null);
    const [heightFitPx, measureBoardRef] = useBoardHeightFit();
    const devicePixelRatio = useDevicePixelRatio();
    // The board element is both the container ref (resize, drag) and the measured board.
    const setBoardContainer = useCallback((el: HTMLDivElement | null) => {
        boardContainerRef.current = el;
        measureBoardRef(el);
    }, [measureBoardRef]);
    const notationScrollRef = useRef<HTMLDivElement>(null);
    // The board side, the size slider and stretching by the corner (chessboard/hooks/useBoardSize.ts).
    const {
        boardSize, isResizing, onBoardSizeChange: handleBoardSizeChange,
        onResizePointerDown: handleResizePointerDown, onResizeDoubleClick: handleResizeDoubleClick,
    } = useBoardSize();

    // An empty name means the player is unknown: on screen "White"/"Black" in the current language instead of it.
    const [whitePlayer, setWhitePlayer] = useState<GamePlayer>({username: '', rating: '1200'});
    const [blackPlayer, setBlackPlayer] = useState<GamePlayer>({username: '', rating: '1200'});
    const shownWhitePlayer = {...whitePlayer, username: whitePlayer.username || t('common.white')};
    const shownBlackPlayer = {...blackPlayer, username: blackPlayer.username || t('common.black')};
    const [ratingInfo, setRatingInfo] = useState<RatingChange | null>(null);

    // The player's own rating line in the game result (a rated game only; the values come with game_over).
    const pvpRatingChange = ownRatingLine(ratingInfo, myColor, isRatedGame);

    // The moment from which the thinking time of one's own move is counted: it goes to the server with the move (time_taken_ms)
    // and is needed for the lag quota and anti-cheat. The game clock is kept by the server, not by this value. Monotonic
    // (performance.now()): a jump of the device clock used to send an hour of thinking or none at all (task 39.100).
    const moveStartTime = useRef<number>(performance.now());

    // Board settings (task 18.4, config/boardPrefs.ts, localStorage regence_board_prefs): last-move display,
    // move input method, "quick move", opponent move animation, order of captured pieces.
    const boardPrefs = useBoardPrefs();
    // The piece currently dragged by the pointer and the pointer coordinates (its "ghost" is drawn over the page); over is
    // the square under the pointer, outlined so the player sees where the piece will land.
    const [dragState, setDragState] = useState<PieceDrag | null>(null);


    // Game result on the board: '1-0', '0-1', '1/2-1/2', '*' (cancelled); null means the game is in progress or there is none.
    const [gameOverResult, setGameOverResult] = useState<string | null>(null);
    const gameOverResultRef = useRef<string | null>(null);
    useEffect(() => {
        gameOverResultRef.current = gameOverResult;
    }, [gameOverResult]);
    // The status line above the move list. The name is historical: besides a draw offer, it shows the start of the
    // game, its result, bot replies and server refusals (see chessboard/status.ts).
    const [drawOfferStatus, setDrawOfferStatus] = useState<GameStatus | null>(null);
    const [rematchStatus, setRematchStatus] = useState<RematchStatus>('none');
    // A ladder game's start is on its way (LadderPanel): the time control is locked meanwhile, so the game is played and
    // saved with the control the server kept for it (task 39.141) - a changed one would be refused at the save.
    const [ladderStarting, setLadderStarting] = useState(false);

    const activeTheme = boardThemeOf(boardThemeKey);
    const activePieceSet = pieceSetOf(pieceSetKey);

    // The chosen time control: minutes and increment. It is the same for both sides; a different starting time is given only by a
    // time handicap (computed by useBotGame or the server).
    const effectiveWhiteBaseMinutes = timeChoice.baseMinutes;
    const effectiveBlackBaseMinutes = effectiveWhiteBaseMinutes;
    const effectiveIncSeconds = timeChoice.incSeconds;

    const isBoardFlipped = (myColor === 'black') !== isManualFlip;

    const playAudio = useCallback((type: SoundEventType) => {
        soundEngine.play(type);
    }, []);

    // Playing with the coach (task 11.3): checking the player's moves and advice, in a bot game and on the free board.
    const coach = useCoachMode(currentUserRating);
    // Called as a plain function (stable, a useCallback of useCoachMode) so a move's callback depends on it, not on the
    // whole coach object that changes with every hint (task 44.10).
    const coachOnPlayerMove = coach.onPlayerMove;
    // Board x-ray (task 12.1): the free board, a bot game with the coach on (except the ladder and
    // tournament), a spectator. Not for the player of a human game in progress (rule 2).
    const xray = useXraySettings();
    // The fresh value of "the game is a training one" for saving the game: useBotGame reads it at the moment of saving.
    const coachAssistedRef = useRef(false);
    coachAssistedRef.current = coach.assisted;
    const isCoachAssisted = useCallback(() => coachAssistedRef.current, []);

    // Handicap (task 21.1): the choice before a bot game and the handicap of the game in progress (for a rematch and the "hourglass clock").
    const [oddsChoice, setOddsChoice] = useState<OddsChoice>({kind: 'none', giver: 'opponent'});
    const [activeOdds, setActiveOdds] = useState<OddsChoice | null>(null);
    const [hourglass, setHourglass] = useState(false);

    // A bot game before the player's own first move: it may still be aborted (canAbortBotGame below), and its clock does not
    // run yet (botClockStarted, task 44.7) - a player who has not begun cannot lose on time.
    const botAwaitsFirstMove = Boolean(activeBot) && !gameId && !botClockStarted(history, myColor);
    // The clock on screen runs in one's own game, in a bot game (from the player's first move) and for a spectator, until the
    // game is over. The coach does not stop it (owner's decision 18.11): its advice appears next to the board, and the game goes on.
    const {
        whiteTimeMs, setWhiteTimeMs, blackTimeMs, setBlackTimeMs, resetLowTimeWarning, applyIncrement,
    } = useClock({
        isTicking: (liveOpponentGame || Boolean(spectatingGameId)) && !gameOverResult && !botPaused && !botAwaitsFirstMove,
        isParticipant: liveOpponentGame && !gameOverResult,
        currentTurn: turnColor(game),
        myColor,
        onLowTime: () => playAudio('low_time'),
        // "Hourglass clock": in a bot game the flag is set by useBotGame, in a human game and for a spectator by useGameSocket.
        hourglass,
    });

    // The result sound for a participant: a win or loss by one's own colour; a draw and a cancelled game have their own sounds.
    const playOutcomeSound = useCallback((result: string, playerColor: 'white' | 'black' = myColorRef.current) => {
        soundEngine.play(OUTCOME_SOUNDS[resultOutcome(result, playerColor)]);
    }, []);

    // Session score: wins, losses and draws since the page was opened; not saved anywhere.
    const {sessionStats, updateSessionStats} = useSessionScore(myColorRef);

    // usePremoves owns setPremove, but is called later (it needs executeMove, and that needs values from useBotGame), so
    // clearPremove reaches it through a ref that is filled right after usePremoves runs in this same render (task 44.10:
    // a dependency list cannot name a value declared further down).
    const setPremoveRef = useRef<(value: null) => void>(() => undefined);
    const clearPremove = useCallback(() => setPremoveRef.current(null), []);

    const {
        selectedBotId, setSelectedBotId, botComment, isBotThinking, savedBotGameId,
        startHistoricalBotGame, startCustomBotGame, botProfileFor, botNameParam, concludeBotGame, exitBotGame,
        isLadderGame, ladderOutcome, customArchetypeId, isTournamentGame, savedTournamentId, offerDrawToBot, switchSides,
        resumeBotGame, botGameInfo, botGameGeneration,
    } = useBotGame({
        game, myColor, gameOverResult, whiteTimeMs, blackTimeMs, isSearching, setIsSearching,
        activeBot, setActiveBot,
        effectiveWhiteBaseMinutes, effectiveBlackBaseMinutes, effectiveIncSeconds, setHourglass,
        currentUsername, currentUserRating,
        setGame, setHistory, setViewIndex, setSelectedSquare, setMyColor, setIsManualFlip, setPendingPromotion,
        clearPremove, setGameOverResult, setRatingInfo, setDrawOfferStatus, setRematchStatus,
        setWhiteTimeMs, setBlackTimeMs, resetLowTimeWarning, applyIncrement,
        moveStartTime, myColorRef, gameIdRef, setGameId, setWhitePlayer, setBlackPlayer,
        playAudio, playOutcomeSound, updateSessionStats,
        isAssisted: isCoachAssisted, onNewGame: coach.reset, holdBot: botPaused,
    });

    const selectedBotProfile = HISTORICAL_BOTS[selectedBotId];
    // A guest (no token; the board is recreated on sign-in, App.tsx keys it by the player - boardKey) plays bots and the free board;
    // games against people, the ladder and watching need an account (task 23.7).
    const guest = !getToken();
    // The bot catalog, measured strengths and the bots' memory of the player (re-read after every saved bot game).
    const {botCatalog, measuredBotRatings, liveBotStrength, botRivals} = useBotDirectory(savedBotGameId);
    // A counted game, ladder or tournament (task A.2): no coach, x-ray or take-back: the server would count such
    // help as a loss anyway or would not count the game.
    const isRatedBotGame = isLadderGame || isTournamentGame;
    // ...so while such a game runs, the coach and the take-back are locked (they open again once it ends).
    const helpLocked = isRatedBotGame && !gameOverResult;
    // A pause is given only by a friendly bot game: in a ladder or tournament game it would let one think without a clock.
    const canPauseBot = Boolean(activeBot) && !gameId && !isRatedBotGame && !gameOverResult;
    // Every bot game may be cancelled until the player's own first move (owner decision of 08.12.2026, task 44.7: if no
    // move has been made, a game can always be cancelled) - casual, ladder and tournament alike; the server ends a ladder
    // or tournament game's session and refuses once the player has moved.
    const canAbortBotGame = botAwaitsFirstMove && !gameOverResult;
    useEffect(() => {
        if (botPaused && !canPauseBot) setBotPaused(false);
    }, [botPaused, canPauseBot]);
    const activeBotProfile = activeBot ? botProfileFor(activeBot) : null;
    // The result panel's "Club coach" cards are a chunk of their own (task 48.10): fetched as the player's game starts, they
    // are there when it ends (GameSummaryPanel.tsx). Watching a game clears the board's own game (useGameSocket), so a
    // spectator, who gets no result panel, fetches nothing.
    const playsGame = activeBot !== null || gameId !== null;
    useEffect(() => {
        if (playsGame) preloadCoachCards();
    }, [playsGame]);
    // The X-ray layer is a chunk of its own too (task 48.10, xray/lazyXrayOverlay.ts): fetched as soon as a mode is on.
    const xrayOn = xray.modes.size > 0;
    useEffect(() => {
        if (xrayOn) preloadXrayOverlay();
    }, [xrayOn]);

    const {
        arenaId, earlyDrawPlies, chatMessages, chatInput, setChatInput, liveGames, queuePlayers, createdInviteCode, inviteCopied,
        startMatchmaking, cancelMatchmaking, resumeSearch, acceptChallenge,
        handleCreatePrivateInvite, handleCopyInviteLink, cancelPrivateInvite, handleSpectateGame, handleSendChatMessage, handleSendChatPreset,
        handleAcceptRematch, handleDeclineRematch, handleOfferDraw, acceptDraw, declineDraw, opponentGone, claimAbandoned,
        berserk, handleBerserk,
    } = useGameSocket({
        gameId, gameIdRef, myColorRef, spectatingGameId, boardHeld: correspondenceId !== null, stateVersionRef,
        gameOverResult, gameOverResultRef, activeBot, currentUsernameRef, inviteCode, navigate,
        effectiveWhiteBaseMinutes, effectiveIncSeconds,
        inviteColorPref, inviteOdds, inviteVariant, ratedChoice, setIsRatedGame, setHourglass,
        setGame, setHistory, setViewIndex, setGameId, setMyColor, setSpectatingGameId, setActiveBot,
        setWhitePlayer, setBlackPlayer, setRatingInfo, setGameOverResult,
        setDrawOfferStatus, setRematchStatus, isSearching, setIsSearching, setIsManualFlip, setSelectedSquare,
        setPendingPromotion, clearPremove, setWhiteTimeMs, setBlackTimeMs,
        setLobbyTab, setShowInvitePanel, moveStartTime, resetLowTimeWarning,
        exitBotGame, playAudio, playOutcomeSound, updateSessionStats,
    });




    // Esc clears the selection, premoves, the promotion window and the appearance dropdown (hooks/useEscapeKey.ts). The
    // arrow keys page through the game (useBoardMoveNavigation below).
    useEscapeKey(() => {
        setPendingPromotion(null);
        clearPremove();
        setSelectedSquare(null);
        setShowAppearanceDropdown(false);
    });

    // Paging through the game: the keys, the buttons under the move list and a click on a move - one set of rules
    // (hooks/useBoardMoveNavigation.ts, viewNavigation.ts).
    const moveNavigation = useBoardMoveNavigation({
        history, viewIndex, setViewIndex, playAudio, onPick: () => setSelectedSquare(null),
    });

    // The move list follows the shown move: the active move to the middle of the list window, and if there is none
    // (hidden or no moves yet) on the live position, scrolling to the end (hooks/useShownMoveInList.ts).
    useShownMoveInList(notationScrollRef, '.active-move-btn', viewIndex, history.length, 'end');

    // A click outside the appearance dropdown closes it.
    useClickOutside(appearanceDropdownRef, () => setShowAppearanceDropdown(false), showAppearanceDropdown);

    // The board takes moves (a click, a drop, a premove's turn) only on the live position of a game still on, not while
    // watching someone else's game, with the bot game paused or an abort on its way.
    const boardTakesMoves = viewIndex === -1 && !gameOverResult && !spectatingGameId && !botPaused && !aborting
        && (!inCorrespondence || correspondenceMayMove);

    // The player's move is the single point for clicks, dragging, premoves and notation input. It checks the turn
    // and legality (chess.js), for a promotion without a chosen piece opens the choice window, then at once shows
    // the move on the board. After that it depends on the mode. A game against a human: the move goes to the server (make_move: the move, command_id
    // so that a repeated send does not apply the move twice, the state version, the thinking time, the "tab
    // was hidden" and "premove" flags); the server confirms it with a move_made event or returns the previous position
    // with an error event. A bot game: the time increment, the coach check (except the ladder and tournament), on mate
    // or a draw, the result and saving. Free board: the coach only. Returns true if the move was made or
    // the promotion window was opened.
    const executeMove = useCallback((
        from: string,
        to: string,
        explicitPromotion?: PromotionPiece,
        isPremoveMove: boolean = false
    ): boolean => {
        if (!boardTakesMoves) return false;

        const piece = game.get(from as Square);
        if (!piece || !mayMoveNow(piece, game.turn(), Boolean(gameId || activeBot || spectatingGameId || inCorrespondence), myColor)) {
            setSelectedSquare(null);
            return false;
        }

        const isPawnPromotion = isPromotionMove(piece, to);

        if (isPawnPromotion && !explicitPromotion && !isPremoveMove) {
            // The piece is chosen only for a legal promotion; an illegal one is dropped like any illegal move.
            setSelectedSquare(null);
            setDragState(null);
            if (!tryMove(game, {from, to, promotion: 'q'})) return false;
            setPendingPromotion({from, to, color: piece.color as 'w' | 'b', isPremove: false});
            return true;
        }

        const chosenPromotion: PromotionPiece = explicitPromotion || 'q';
        // An illegal move is dropped (tryMove: null instead of chess.js's exception, 48.13 step 99); only the move itself
        // is guarded - an error in what follows it is a defect to see, not a refused move.
        const played = tryMove(game, {from, to, ...(isPawnPromotion ? {promotion: chosenPromotion} : {})});
        if (!played) {
            setSelectedSquare(null);
            setDragState(null);
            return false;
        }
        const {next: nextGame, move} = played;
        const timeTaken = isPremoveMove ? 0 : Math.max(0, performance.now() - moveStartTime.current);
        const uciMove = moveUci(move);
        const newHistory = nextGame.history({verbose: true});

        if (activeBot) {
            applyIncrement(myColor, effectiveIncSeconds);
        }

        setPendingPromotion(null);
        setGame(nextGame);
        setHistory(newHistory);
        setViewIndex(-1);
        if (!gameId && !nextGame.isGameOver()) {
            // In PvP the move sound is played by applyMoveMadeSnapshot when the server echoes
            // move_made (both players receive it); otherwise one's own move sounds
            // twice: at once here and again from the echo. On the final move (mate/stalemate)
            // only the outcome is played: the sound of the move itself would be a redundant duplicate.
            playAudio(resolveMoveSound(move.san));
        }
        moveStartTime.current = performance.now();
        // The coach is engine help: never in a game against a person, live or by correspondence.
        if (!gameId && !inCorrespondence && !isRatedBotGame && !nextGame.isGameOver()) {
            coachOnPlayerMove(game, game.fen(), uciMove, nextGame.fen());
        }

        if (gameId) {
            gameSocket.send('make_move', moveMessage({
                gameId, move: uciMove, stateVersion: stateVersionRef.current, fen: game.fen(),
                timeTakenMs: timeTaken, windowBlurred: document.hidden, isPremove: isPremoveMove,
            }));
        } else if (inCorrespondence) {
            correspondenceMove(uciMove);   // the answer puts the server's position back on the board
        } else if (activeBot && nextGame.isGameOver()) {
            const result = finishedPositionResult(nextGame);
            concludeBotGame(activeBot, myColor, result, botGameOverStatus(botNameParam(activeBot), result, !guest),
                nextGame);
        }
        setSelectedSquare(null);
        setDragState(null);
        return true;
    }, [game, gameId, activeBot, spectatingGameId, myColor, boardTakesMoves, playAudio, concludeBotGame, applyIncrement, effectiveIncSeconds, isRatedBotGame, coachOnPlayerMove, botNameParam, guest, inCorrespondence, correspondenceMove]);

    const {premove, premoves, premoveView, setPremove, scheduleOrPromotePremove} = usePremoves({
        game,
        myColor,
        gameOverResult,
        viewIndex,
        isOpponentControlled: liveOpponentGame,
        executeMove,
        playAudio,
        clearSelection: useCallback(() => {
            setSelectedSquare(null);
            setDragState(null);
            setPendingPromotion(null);
        }, []),
        openPromotionDialog: useCallback((p) => setPendingPromotion(p), []),
        // One queue per live game across the player's tabs (task 41.8); a bot game lives in one tab only.
        syncKey: gameId ? String(gameId) : null,
    });
    setPremoveRef.current = setPremove;

    // Piece dragging (hooks/usePieceDrag.ts): the pointer is followed on window, and the release reports the square the piece
    // landed on. On the opponent's turn a release sets a premove, on one's own it makes a move; a release on the starting
    // square is a tap.
    usePieceDrag({
        drag: dragState, setDrag: setDragState, boardRef: boardContainerRef, flipped: isBoardFlipped,
        onRelease: (from, targetSquare) => {
            if (!targetSquare || targetSquare === from) {
                // A tap: the piece stays selected for a tap on the destination; a tap on an already selected piece
                // releases it. The click the browser sends after the tap is skipped (TAP_CLICK_WINDOW_MS).
                if (pressOnSelectedRef.current) setSelectedSquare(null);
                tapClickRef.current = {square: from, at: Date.now()};
                return;
            }
            if (gameOnBoard && turnColor(game) !== myColor) {
                scheduleOrPromotePremove(from, targetSquare);
            } else {
                executeMove(from, targetSquare);
            }
        },
    });

    // Puts a position on the board as the live one, with no result and nothing pending: no selection, promotion window,
    // premove or status line. The one rule for a reset board, a take-back and a position loaded from FEN.
    const showPosition = (position: BoardRules) => {
        putPosition(position);
        setGameOverResult(null);
        setDrawOfferStatus(null);
    };

    // The move in hand is dropped - a premove and an open promotion choice - when the position or the game changes under
    // it (a new position, an abort, a resignation) or the player cancels it with a right click.
    const dropMoveInHand = () => {
        setPendingPromotion(null);
        setPremove(null);
    };

    // Puts a position on the board as the live one with nothing pending (no selection, promotion window or premove), and
    // keeps the game's result and status line: the coach's take-back inside a running game; showPosition adds the reset.
    const putPosition = (position: BoardRules) => {
        setGame(position);
        setHistory(position.history({verbose: true}));
        setViewIndex(-1);
        setSelectedSquare(null);
        dropMoveInHand();
    };

    // A correspondence game's answer from the server is the position on the board (the player's own move was shown at
    // once and comes back the same; a refused one is taken back, as the revision grows), and an answer with nothing new
    // keeps the move the player is looking at; the players' names go on the bars, the player's colour turns the board, and a move
    // of the opponent that arrives sounds like one in a live game.
    const correspondenceMovesShown = useRef(-1);
    useEffect(() => {
        if (!correspondenceView) {
            correspondenceMovesShown.current = -1;
            return;
        }
        const position = rulesOfCorrespondence(correspondenceView);
        if (!position) return;
        const color = correspondenceView.my_color ?? 'white';
        setMyColor(color);
        myColorRef.current = color;
        setWhitePlayer({username: correspondenceView.white.username ?? '?', rating: ''});
        setBlackPlayer({username: correspondenceView.black.username ?? '?', rating: ''});
        const last = position.history({verbose: true}).at(-1);
        const arrived = correspondenceMovesShown.current >= 0 && correspondenceView.moves.length > correspondenceMovesShown.current;
        if (arrived && last && last.color !== color[0]) playAudio(resolveMoveSound(last.san));
        correspondenceMovesShown.current = correspondenceView.moves.length;
        putPosition(position);
    }, [correspondenceView, correspondence.revision]); // eslint-disable-line react-hooks/exhaustive-deps -- the server's answer alone puts the position

    const handleLeaveSpectate = () => {
        if (spectatingGameId) {
            gameSocket.send('leave_spectate', {game_id: spectatingGameId});
        }
        setSpectatingGameId(null);
        handleResetSandbox();
    };

    // The game as the last render saw it, for a handler that waits on the player or the server (tasks 39.68, 39.74): after
    // an await only the same game, still in progress, may be changed by the answer (hooks/useLiveGameQuestion.ts).
    const gameQuestion = useLiveGameQuestion({gameId, activeBot, game, myColor, gameOverResult}, botGameGeneration);

    // Cancelling a game: against a human before the second ply, the server decides (abort_game -> game_over with the result
    // '*'); a casual bot game before the player's first move (task 44.7) ends here with no result - nothing is saved, the
    // bot stops, the snapshot goes (the live-game effect below clears it once gameOverResult is set). A ladder or tournament
    // game waits for the server first; its answer then changes only the same game still in progress (task 39.74).
    const handleAbortGame = () => {
        if (activeBot && !gameId) {
            if (!canAbortBotGame || abortingRef.current) return;
            abortingRef.current = true;
            setAborting(true);
            const asked = gameQuestion.ask();
            void (async () => {
                try {
                    // A ladder or tournament game is cancelled on the server too: its session goes, the game stays unplayed.
                    if (isLadderGame) await ladderApi.abort(botGameInfo().ladderSessionId);
                    else if (isTournamentGame && tournamentLinkId && tournamentGameRefId) {
                        await abortMyGame(tournamentLinkId, tournamentGameRefId);
                    }
                } catch (err) {
                    showFailure()(err);
                    return;
                } finally {
                    abortingRef.current = false;
                    setAborting(false);
                }
                // The server's answer may come after the game ended or another began (task 39.74): the real result stays.
                if (!gameQuestion.stillOn(asked)) return;
                dropMoveInHand();
                setGameOverResult('*');
                setDrawOfferStatus(status('status.botAborted'));
                playAudio('decline');
            })();
            return;
        }
        if (!gameId || gameOverResult || history.length >= 2) return;
        dropMoveInHand();
        gameSocket.send('abort_game', {game_id: gameId});
    };

    // Rematch: for a human, an offer through the server (offer_rematch), against a bot, a new game at once with the other colour.
    const handleOfferRematch = () => {
        if (gameId && gameOverResult) {
            gameSocket.send('offer_rematch', {game_id: gameId});
            setRematchStatus('offered_by_me');
            playAudio('premove');
        } else if (activeBot && gameOverResult) {
            const nextColor = otherColor(myColor);
            // A rematch uses the same starting position as the played game; with a handicap, the same handicap (the position
            // is recomputed: the colours change).
            if (activeOdds) startHistoricalBotGame(activeBot, nextColor, null, {odds: activeOdds});
            else startHistoricalBotGame(activeBot, nextColor, startFen);
        }
    };

    // Resignation (after confirmation): in a game against a human the server announces the result (resign -> game_over), in a game against a
    // bot the result is set at once and the game is saved with the reason "resignation". The answer acts on the game as it is
    // when the player answers, and only if it is still the same game and still in progress (task 39.68): otherwise "Yes"
    // changes nothing - the real result stays on the screen, in the session score and in the archive.
    const handleResign = async () => {
        const asked = gameQuestion.ask();
        if ((!asked.game.gameId && !asked.game.activeBot) || asked.game.gameOverResult) return;
        if (!(await confirmAction(t('controls.resignConfirm')))) return;
        if (!gameQuestion.stillOn(asked)) return;
        const now = gameQuestion.current();
        dropMoveInHand();
        if (now.gameId) {
            gameSocket.send('resign', {game_id: now.gameId});
        } else if (now.activeBot) {
            const res = winFor(otherColor(now.myColor));
            concludeBotGame(now.activeBot, now.myColor, res,
                status('status.resigned', {bot: botNameParam(now.activeBot), result: res}), now.game, 'resignation');
        }
    };

    // Play the other side of a bot game (task 53.12): the player confirms that the game so far is not saved, and the answer
    // acts only on the same game still in progress (gameQuestion, as for resigning) - a game that ended meanwhile stays, and
    // a second quick click, asked about the game the first click already left, does nothing. Entering the new game drops
    // the move in hand (a premove, a promotion window); a pause ends with the old game, since the new one starts like any
    // new game - its clock runs and the bot moves if it is to move; the status line, a live region, says which side the
    // player now has, for a screen reader as much as for the eye.
    const handleSwitchSides = async () => {
        const asked = gameQuestion.ask();
        if (!asked.game.activeBot || asked.game.gameOverResult) return;
        if (!(await confirmAction(t('controls.switchSidesConfirm')))) return;
        if (!gameQuestion.stillOn(asked)) return;
        if (switchSides()) {
            setBotPaused(false);
            setDrawOfferStatus(status(asked.game.myColor === 'white' ? 'status.sidesSwitchedBlack' : 'status.sidesSwitchedWhite'));
        }
    };

    // Return to an empty free board: sandbox reset, "To lobby" after a game against a human, leaving spectating.
    // A game against a human in progress cannot be left this way.
    const handleResetSandbox = () => {
        if (gameId && !gameOverResult) return;
        if (gameId && (rematchStatus === 'offered_by_me' || rematchStatus === 'offered_by_opponent')) {
            // On leaving a finished game, we withdraw a pending rematch offer: otherwise the opponent could
            // accept it later and drag the player into a game they no longer expect.
            gameSocket.send('decline_rematch', {game_id: gameId});
        }
        setRematchStatus('none');
        gameIdRef.current = null;
        setGameId(null);
        exitBotGame();
        resetLowTimeWarning();
        setRatingInfo(null);
        showPosition(newRules(false));
    };

    // A new game started from the "New game" window right after a game against a human leaves that game first, as
    // "To the lobby" does: a pending rematch is withdrawn, so the opponent cannot pull the player into it while the
    // player already searches or waits for a friend (task 39.26). Only opening and closing the window leaves it alone.
    const leaveFinishedGame = () => {
        if (gameId && gameOverResult) handleResetSandbox();
    };

    // "Switch" on coach advice: the position before the player's move. The game did not wait for the advice, so the bot may have already replied;
    // then its move is taken back too; the increment for each undone move is removed from its own side.
    const handleCoachTakeBack = () => {
        const previous = coach.takeBack();
        if (!previous) return;
        if (activeBot) {
            applyIncrement(myColor, -effectiveIncSeconds);
            if (game.history().length - previous.history().length > 1) {
                applyIncrement(otherColor(myColor), -effectiveIncSeconds);
            }
        }
        putPosition(previous);
        moveStartTime.current = performance.now();
        playAudio('move');
    };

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

    const handleCoachAdvice = () => {
        void coach.requestHint(game.fen());
    };
    // Auxiliary board: a copy of the current position; on every opening, fresh from the game position.
    const [auxOpen, setAuxOpen] = useState(false);

    // Arrows and the explanation belong to the position they were requested for: any move clears them.
    const coachClearOverlay = coach.clearOverlay;
    const currentFen = game.fen();
    useEffect(() => {
        coachClearOverlay();
    }, [currentFen, coachClearOverlay]);

    // Take-back on the free board and in an ordinary bot game. In a bot game two plies are removed:
    // the bot's reply and one's own move, so that the turn returns to the player. The clocks are not returned.
    const handleUndoSandboxMove = () => {
        if (gameId || spectatingGameId || history.length === 0 || isBotThinking || !!gameOverResult) return;
        // A ladder or tournament game has no take-backs (the server would not count such a game anyway).
        if (isRatedBotGame) return;
        coach.keepMove();
        showPosition(takeBackPosition(game, Boolean(activeBot), myColor));
        playAudio('move');
    };

    const handlePromotionSelect = (pieceType: PromotionPiece) => {
        if (!pendingPromotion) return;
        const {from, to, isPremove} = pendingPromotion;
        setPendingPromotion(null);
        if (isPremove) {
            scheduleOrPromotePremove(from, to, pieceType);
        } else {
            executeMove(from, to, pieceType, false);
        }
    };

    // Click on a square: the tap's echo and a board that takes no clicks are filtered here, the rest is decided by the pure
    // squareClickAction (chessboard/squareClick.ts: selection, a move, a premove, clearing the premoves, a quick move).
    const handleSquareClick = (squareId: string) => {
        const tap = tapClickRef.current;
        if (tap && tap.square === squareId && Date.now() - tap.at < TAP_CLICK_WINDOW_MS) {
            tapClickRef.current = null;
            return;
        }
        if (!boardTakesMoves) return;

        const action = squareClickAction({
            square: squareId, selected: selectedSquare, promotionOpen: Boolean(pendingPromotion), turn: game.turn(),
            myColor, inGame: gameOnBoard, freeBoard: !opponentGame,
            pieceAt: (square) => game.get(square as Square), premovePieceAt: (square) => premoveView.get(square as never),
            premoveSet: Boolean(premove), quickMove: boardPrefs.quickMove, chess960: isChess960(game),
        });
        switch (action.kind) {
            case 'closePromotion': setPendingPromotion(null); break;
            case 'select': setSelectedSquare(action.square); break;
            case 'deselect': setSelectedSquare(null); break;
            case 'premove': scheduleOrPromotePremove(action.from, action.to); break;
            case 'clearPremove': setPremove(null); break;
            case 'move': executeMove(action.from, action.to); break;
            case 'quickMove': {
                // "Quick move" (task 18.4): only one piece can go to this square, so the move is made at once.
                const from = quickMoveFrom(game.moves({verbose: true}), action.to);
                if (from) executeMove(from, action.to);
                break;
            }
            case 'none': break;
        }
    };

    // Starting position of the game on the board: null means the ordinary setup.
    const startFen = customStartFen(game);

    // Position on screen: the live one or, when viewing history, restored by replaying moves from the start of the game.
    const currentGame = shownPosition(game, history, viewIndex, startFen);
    // While premoves are set, the board shows pieces on their squares (a premove chain, task B.2).
    const boardState = (viewIndex === -1 && premoves.length > 0 ? premoveView : currentGame).board();
    // The player's right-button marks (task B.1); cleared when the position changes. While a premove is set or a
    // promotion is being chosen, the right button cancels them (onContextMenu below) and draws no arrow. A selected piece does not
    // interfere with marks: the right button clears the selection and draws an arrow; calculating a variation does not require releasing the piece first.
    const annotations = useBoardAnnotations(currentGame.fen(), !(premove || pendingPromotion));
    const boardSituation = {
        gameId, spectating: Boolean(spectatingGameId) || (inCorrespondence && !correspondencePlayer),
        botGame: Boolean(activeBot), countedBotGame: isRatedBotGame, coachOn: coach.enabled, correspondencePlayer,
    };
    const xrayAvailable = xrayAllowed(boardSituation);
    // "Own" side: in a bot game, the player's colour; on the free board and for a spectator, the side to move.
    const xraySide: 'w' | 'b' = activeBot && !spectatingGameId ? colorLetter(myColor) : currentGame.turn();
    // Right column tabs (hooks/useSideTabs.ts, availableSideTabs). A hidden tab stays in the markup and is just not shown:
    // a message draft, the auxiliary board and settings are not reset when switching.
    const sideTabs = availableSideTabs(boardSituation);
    const gameRunning = Boolean(spectatingGameId) || (liveOpponentGame && !gameOverResult) || (correspondencePlayer && !correspondenceOver);
    // The same, read by an answer that arrives later (the Fischer setup request); and whether that request is on its way.
    const gameRunningNow = useRef(false);
    gameRunningNow.current = Boolean(gameRunning);
    const fischerSetupPending = useRef(false);
    // The arena around the player's own arena game (hooks/useArenaGameView.ts): the tournament panel instead of the hall,
    // the places on the player bars, and whether this game's end takes the player back to the arena by itself.
    const arenaView = useArenaGameView({arenaId, gameId, finished: Boolean(gameOverResult), spectating: Boolean(spectatingGameId)});
    const arenaPanelShown = arenaView.panelShown;
    const placeOf = arenaView.placeOf;
    // A new release does not reload the page mid-game (services/releaseCheck.ts); it is taken once the game is over.
    useEffect(() => {
        setGameInProgress(gameRunning);
        return () => setGameInProgress(false);
    }, [gameRunning]);
    // "New game" window (owner's scheme 18.11, hooks/useNewGameWindow.ts): not while a game runs, closes when one starts.
    const newGameWindow = useNewGameWindow(gameRunning);
    const newGameShown = newGameWindow.shown;
    // The shown tab, the coach tab opening itself on a blunder warning, unread chat (hooks/useSideTabs.ts).
    const {shownTab, selectTab, chatUnread} = useSideTabs(sideTabs, coach.pending?.status === 'warning', chatMessages.length);
    const SIDE_TAB_ICONS = {moves: ListOrdered, chat: MessageSquare, coach: GraduationCap, xray: ScanEye};
    // For a spectator the chat panel has a "Leave spectating" button: it is always visible, on any tab, and a separate
    // "Chat" tab does not exist for a spectator.
    const tabPanel = (id: SideTab) => ({
        role: 'tabpanel' as const,
        'data-testid': `side-panel-${id}`,
        className: shownTab === id || (id === 'chat' && spectatingGameId) ? 'contents' : 'hidden',
    });

    const material = calculateMaterialBalance(boardState);

    const activeMoveIndex = viewIndex === -1 ? history.length - 1 : viewIndex;
    // One's own game is in progress (against a human or a bot): not finished and the player is a participant, not a spectator.
    const liveGame = liveOpponentGame && !gameOverResult && !spectatingGameId;
    // Blindfold play (task 19.5, hooks/useBlindfoldGame.ts): turned on at an unrated game's start, marked in the archive at
    // the end of a friendly game against a human.
    const blind = useBlindfoldGame({
        liveGame, moves: history.length, unrated: activeBot ? !isRatedBotGame : !isRatedGame,
        finishedFriendlyGameId: gameId && gameOverResult && !activeBot && !isRatedGame ? gameId : null,
    });
    // Blindfold: which pieces are visible (null means all are visible: an ordinary game, a peek or a finished game).
    const blindVisible = blind.level > 0 && liveGame && blind.peekUntil <= Date.now()
        ? visibleSquares(blind.level, boardState, history.slice(0, activeMoveIndex + 1), colorLetter(myColor))
        : null;

    // Opponent move animation (task 18.4, hooks/useOpponentMoveAnimation.ts): only a new opponent move in a live game
    // against a bot or a human, shown at its live position.
    const moveAnim = useOpponentMoveAnimation(history, colorLetter(myColor),
        boardPrefs.animateOpponent && viewIndex === -1 && opponentGame);
    const lastMove = activeMoveIndex >= 0 ? history[activeMoveIndex] : null;

    // Squares the selected piece can go to (hint dots): only on one's own turn and on the live position.
    const isMyTurnNow = !opponentGame || turnColor(currentGame) === myColor;
    const legalTargetSquares = selectedSquare && viewIndex === -1 && !gameOverResult && isMyTurnNow
        ? moveTargets(currentGame, selectedSquare)
        : new Set<string>();

    const {ranks: displayedRanks, files: displayedFiles} = boardAxes(isBoardFlipped);
    // The marks every square shows (chessboard/squareMarks.ts).
    const squareMarkContext = {
        selected: selectedSquare, lastMove, lastMoveStyle: boardPrefs.lastMove, premoves, targets: legalTargetSquares,
        drag: dragState,
    };
    // Accessibility (task 26.3): the board can be played from the keyboard: button squares with a label "e4, white knight", arrows and
    // Enter/Space (like a click: select a piece, make a move); a hook shared with the puzzle board, useBoardKeyboard.
    const boardKeys = useBoardKeyboard(`${displayedFiles[0]}${displayedRanks[0]}`, isBoardFlipped, handleSquareClick);

    const topIsWhite = isBoardFlipped;
    // Berserk marks belong to a game between humans (one's own or watched), not to a bot or the free board.
    const isLivePvp = Boolean(gameId || spectatingGameId);
    // Berserk is offered before one's own first move (chessboard/berserk.ts, the server's moves_made_by rule).
    const canBerserk = canBerserkNow({
        ownPvpGame: Boolean(gameId), allowed: berserk.allowed, finished: Boolean(gameOverResult), taken: berserk[myColor],
        plies: history.length, turn: game.turn(), myColor,
    });
    // "Captured pieces" are computed from the full set: for a game from a custom position this
    // would be almost the whole set from the first move. We show only the material advantage.
    const showCaptured = startFen === null;
    // Order of captured pieces (task 18.4): by value, by kind or by order of capture.
    const captured = orderCaptured(boardPrefs.captured, {white: material.whiteCapturedSymbols, black: material.blackCapturedSymbols},
        history.slice(0, activeMoveIndex + 1));

    const movePairs = pairHalfMoves(history, startFen);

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

    // Tournament game (task 15.3): the hall's time control is set to the tournament one, and the game starts when it is applied:
    // that way the time increments of the player and the bot match the tournament's, and the server will accept saving.
    const routeLocation = useLocation();
    // What the page that sent the player here asks for (chessboard/routeIntent.ts).
    const routeIntent = boardRouteIntent(routeLocation.state);
    // A taken intent leaves the router's state, so a reload does not repeat it (useRouteIntent).
    const clearRouteIntent = () => navigate('.', {replace: true, state: null});
    const tournamentStart = routeIntent.tournamentGame;
    // The board is taken: one's own game against a human (finished or not, until "To the lobby") or a bot game still in
    // progress. A sent game (a tournament, a guest's or the first one) waits until it is free.
    const boardBusy = Boolean(gameId) || (Boolean(activeBot) && !gameOverResult);
    // The tournament and tournament game the game on the board belongs to, for the TournamentGameBar banner and the
    // abort; a tournament game sent by the previous page starts once its time control is applied (useTournamentGameStart).
    const tournamentLink = useTournamentGameStart({
        intent: tournamentStart,
        boardFree: !boardBusy,
        applyControl: timeChoice.applyControl,
        baseMinutes: effectiveWhiteBaseMinutes,
        incSeconds: effectiveIncSeconds,
        start: (tournamentGame) => {
            const options = {tournamentGameId: tournamentGame.gameId};
            if (tournamentGame.custom) {
                startCustomBotGame(tournamentGame.custom, tournamentGame.color, null, options);
            } else if (tournamentGame.botId) {
                startHistoricalBotGame(tournamentGame.botId as HistoricalBotId, tournamentGame.color, null, options);
            }
        },
        takeIntent: clearRouteIntent,
    });
    const tournamentLinkId = tournamentLink.tournamentId;
    const tournamentGameRefId = tournamentLink.tournamentGameId;
    const inTournamentGame = Boolean(tournamentLinkId && (isTournamentGame || savedTournamentId));

    // A bot game survives a page reload and leaving the board; one tab of the browser owns its snapshot, resumes, writes
    // and clears it (useBotGameSnapshot, task 41.8). The board resumes only when it opens free: no PvP, bot, spectated
    // game or start of another game sent by the previous page.
    const botGameLive = Boolean(activeBot) && !gameId && !gameOverResult;
    useBotGameSnapshot({
        live: botGameLive, bot: activeBot, position: game, paused: botPaused,
        record: () => {
            if (!botGameLive || !activeBot || !currentUsername) return null;
            const info = botGameInfo();
            return {
                username: currentUsername, botId: activeBot, custom: info.custom, color: myColor, pgn: game.pgn(),
                whiteTimeMs, blackTimeMs, baseMinutes: effectiveWhiteBaseMinutes, incrementSeconds: effectiveIncSeconds,
                odds: activeOdds ? {kind: activeOdds.kind, giver: activeOdds.giver} : null,
                ladder: info.ladder, ladderSessionId: info.ladderSessionId, tournamentGameId: info.tournamentGameId,
                tournamentId: tournamentLinkId,
                paused: botPaused,
            };
        },
        resumeFor: currentUsername && !gameOnBoard && !inCorrespondence
            && !startsBotGame(boardRouteIntent(routeLocation.state)) ? currentUsername : null,
        onResume: (snapshot) => {
            timeChoice.applyControl(snapshot.baseMinutes, snapshot.incrementSeconds);
            setActiveOdds(snapshot.odds as OddsChoice | null);
            tournamentLink.setLink(snapshot.tournamentId, snapshot.tournamentGameId);
            setBotPaused(snapshot.paused === true);
            return resumeBotGame(snapshot);
        },
        onOtherTab: () => setDrawOfferStatus(status('status.botGameInOtherTab')),
    });

    // A game against a master of the past from the catalog (task 28.5): the same character as in the "Time Machine", but outside a tournament.
    // On the board the name is in the player's language, the game goes to the archive under the name from the PGN.
    useRouteIntent(routeIntent.guestGame, (guestGame) => {
        if (boardBusy) return NOT_NOW;
        setActiveOdds(null);
        startCustomBotGame({name: guestGame.name, savedName: guestGame.savedName, config: guestGame.config}, guestGame.color, null);
    }, clearRouteIntent);

    // The first game after registration (task 17.8): an archetype by the starting rating, the player plays White.
    useRouteIntent(routeIntent.firstGame, (firstGame) => {
        if (boardBusy) return NOT_NOW;
        fetchBotCatalog()
            .then((catalog) => {
                const archetype = pickFirstOpponent(catalog.archetypes, firstGame.rating);
                if (!archetype) return;
                startCustomBotGame(archetypeOpponent(archetype.id, archetype.config), 'white', null);
            })
            .catch(showFailure());
    }, clearRouteIntent);

    // "New game" from the Play menu (48.24, step 2b): the window opens at once, unless a game is already on the board.
    useRouteIntent(routeIntent.newGame, () => {
        if (!gameRunning) newGameWindow.open();
    }, clearRouteIntent);

    // Chess960 from the menu or the trainers (/play/960, task 48.35): the window opens at a historical bot with the
    // Fischer variant chosen - the game is played on this board like any other.
    useRouteIntent(routeIntent.chess960, () => {
        if (gameRunning) return;
        setBotVariant('chess960');
        setBotsView('historical');
        rememberOpponent('bot');
        newGameWindow.open();
    }, clearRouteIntent);

    // "Review with the coach" from the puzzle page (13.3): the puzzle position goes to the free board, the coach is on.
    useRouteIntent(routeIntent.analyzeFen, (analyzeFen) => {
        if (opponentGame) return NOT_NOW;
        if (handleLoadFen(analyzeFen) === null) coach.setEnabled(true);
    }, clearRouteIntent);

    // "Watch" from the "Viewing" page (16.3): spectator mode for a game from location.state. Watching goes through the
    // game socket, which only a signed-in player has: a guest is asked to sign in.
    useRouteIntent(routeIntent.spectate, (spectateId) => {
        if (gameId) return NOT_NOW;
        if (guest) requestSignIn();
        else handleSpectateGame(spectateId);
    }, clearRouteIntent);

    // The terms a challenge is made with (a direct challenge, the own lobby card): the chosen control and rating choice.
    const challengeTerms = {...controlMs(effectiveWhiteBaseMinutes, effectiveIncSeconds), rated: ratedChoice};

    // A direct challenge from the profile (17.1): a private invitation, sent to the opponent once the server created it
    // (useDirectChallenge); the card shows the terms the invitation was created with.
    const directChallenge = useDirectChallenge({
        target: routeIntent.challenge,
        boardFree: !gameId,
        createInvite: handleCreatePrivateInvite,
        inviteCode: createdInviteCode,
        terms: challengeTerms,
        send: (target, code) => socialApi.challenge(target, code),
        cancelInvite: cancelPrivateInvite,
        takeIntent: clearRouteIntent,
        onFailure: showFailure(),
    });
    const challengeSent = directChallenge.sent;
    // The time control picker of the game hall: the "New game" window and the challenge window (44.14) share it and its state.
    const timeControlPicker = (
        <TimeControlPicker
            selectedTimeControl={timeChoice.selected}
            manualBaseMinutes={timeChoice.manualBaseMinutes}
            manualIncSeconds={timeChoice.manualIncSeconds}
            onManualBaseMinutesChange={timeChoice.setManualBaseMinutes}
            onManualIncSecondsChange={timeChoice.setManualIncSeconds}
            onSelect={timeChoice.pick}
            disabled={isSearching || gameRunning || ladderStarting}
        />
    );

    // "Your challenge" in the lobby: the player's own row of the lobby list (what the others see), from the moment the
    // search began; a challenge the server still lists after a reload shows the search again (useOwnLobbyChallenge).
    const ownChallenge = useOwnLobbyChallenge({
        queuePlayers, userId: currentUserId, isSearching, gameRunning, resumeSearch,
        terms: challengeTerms,
    });
    const ownLobbyEntry = ownChallenge.entry;

    // Sets a position from FEN on the free board (the input field under the move list and "Review with the coach");
    // returns an error text or null. After loading, "start from this position" is marked for a bot game.
    const handleLoadFen = (fen: string): string | null => {
        const error = validateFen(fen);
        if (error) return error;
        showPosition(rulesForFen(fen.trim()));
        setStartFromPosition(true);
        playAudio('move');
        return null;
    };

    // Piece image of the chosen set (chessboard/PieceImage.tsx), with the short transform transition of the play board.
    const renderPieceSvg = (piece: { type: string; color: string }) => (
        <PieceImage piece={piece} pieceSet={pieceSetKey} boardTheme={boardThemeKey} animated/>
    );

    // One's own challenge is not shown in the lobby list.
    const filteredQueue = ownChallenge.others;
    // Size the board is drawn at: the saved one, but no wider than the window (on a phone almost the full width).
    // Also capped by the measured free height (useBoardHeightFit): the constants describe the usual layout, the
    // measurement catches anything extra around the board (a banner, a bar), so the board is never cut. Then rounded
    // down to squares of whole device pixels (ui/boardGeometry.ts): the board fills its box with no frame, and a side the
    // page computes is a fraction of a device pixel a square, which the browser paints a pixel apart.
    const responsiveBoardPx = squareGridIn(
        drawnBoardPx(boardSize, windowWidth(), BOARD_WINDOW_MARGIN_PX, heightFitPx), devicePixelRatio).outer;

    // Tournament game: the tournament, round, opponent, table; after the game, the next game and a path to the tournament. After the end of the
    // game it stands next to the end-of-game buttons, above the result (owner's feedback 18.11: the button back to the tournament was not
    // visible: the result pushed it past the column edge).
    const tournamentBar = inTournamentGame && tournamentLinkId ? (
        <TournamentGameBar tournamentId={savedTournamentId ?? tournamentLinkId} tournamentGameId={tournamentGameRefId}
                           gameOver={Boolean(gameOverResult)}/>
    ) : null;

    // Game control panel. Not shown to a spectator: "take back" and "reset the board" would spoil someone else's game on
    // their screen (leaving is in the chat panel). During a game it is at the bottom of the right column; after the end, right under the navigation,
    // above the "Game result": otherwise the result pushed "Game analysis", "Rematch" and "To lobby" past the column edge (owner's
    // feedback 18.11).
    const liveControlsPanel = (
        <GameControlsPanel
            mode={gameId ? 'pvp' : activeBot ? 'bot' : 'sandbox'}
            hideRematch={inTournamentGame || Boolean(arenaId)}
            gameId={gameId}
            savedBotGameId={savedBotGameId}
            historyLength={history.length}
            earlyDrawPlies={earlyDrawPlies}
            gameOverResult={gameOverResult}
            rematchStatus={rematchStatus}
            isBotThinking={isBotThinking}
            whitePlayer={shownWhitePlayer}
            blackPlayer={shownBlackPlayer}
            navigate={navigate}
            onAbortGame={handleAbortGame}
            canAbortBotGame={canAbortBotGame && !aborting}
            onPauseToggle={canPauseBot ? () => setBotPaused((p) => !p) : undefined}
            paused={botPaused}
            onBerserk={canBerserk ? handleBerserk : undefined}
            onResign={handleResign}
            onOfferDraw={activeBot ? () => void offerDrawToBot() : handleOfferDraw}
            onSwitchSides={switchSidesAllowed({bot: activeBot, over: Boolean(gameOverResult), ladder: isLadderGame,
                tournament: isTournamentGame}) ? () => void handleSwitchSides() : undefined}
            onAcceptRematch={handleAcceptRematch}
            onDeclineRematch={handleDeclineRematch}
            onOfferRematch={handleOfferRematch}
            onResetSandbox={handleResetSandbox}
            onUndoSandboxMove={handleUndoSandboxMove}
            undoLocked={helpLocked}
        />
    );

    const controlsPanel = inCorrespondence
        ? <Suspense fallback={null}><CorrespondenceControls game={correspondence}/></Suspense> : liveControlsPanel;

    // Player bars: the side at the top of the board and the side at the bottom; their place depends on barsBeside. A
    // correspondence game names its players and has no clock (its deadline is in CorrespondenceControls).
    const showGameInfo = gameOnBoard;
    const clockRunning = showGameInfo && !gameOverResult && !botPaused;
    const barWidthPx = barsBeside ? undefined : responsiveBoardPx;
    // One bar per colour; the top one names an idle side by its colour, the bottom one as the player's own ("You play White").
    // The bot's profile goes on the opponent's side; the clock runs on the side to move.
    const barPlayers = {white: shownWhitePlayer, black: shownBlackPlayer};
    const barAdvantage = {white: material.whiteAdvantage, black: material.blackAdvantage};
    const barClocks = {white: whiteTimeMs, black: blackTimeMs};
    const playerBar = (side: 'white' | 'black', idleLabel: string) => {
        const player = barPlayers[side];
        return (
            <PlayerInfoBar
                boardWidthPx={barWidthPx}
                isResizing={isResizing}
                botProfile={side !== myColor ? activeBotProfile : null}
                isWhiteSide={side === 'white'}
                idleLabel={idleLabel}
                showGameInfo={showGameInfo}
                playerInfo={player}
                arenaPlace={placeOf(player.username)}
                berserk={isLivePvp && berserk[side]}
                hasRatingInfo={!!ratingInfo && isRatedGame}
                ratingDelta={sideRatingChange(ratingInfo, side).delta}
                capturedSymbols={showCaptured ? captured[side] : []}
                advantage={barAdvantage[side]}
                timeMs={barClocks[side]}
                clock={!inCorrespondence}
                running={clockRunning && turnColor(game) === side}
            />
        );
    };
    const topSide = topIsWhite ? 'white' : 'black';
    const bottomSide = topIsWhite ? 'black' : 'white';
    const topBar = playerBar(topSide, t(topIsWhite ? 'board.idleWhite' : 'board.idleBlack'));
    const bottomBar = playerBar(bottomSide, t(topIsWhite ? 'board.youBlack' : 'board.youWhite'));

    return (
        <div
            className="w-full max-w-[1920px] h-full flex flex-col xl:flex-row items-center xl:items-stretch justify-between gap-3 px-1 xl:overflow-hidden relative">
            {dragState && (
                <DragGhost x={dragState.x} y={dragState.y} squarePx={responsiveBoardPx / 8}>
                    {/* In blindfold play a dragged hidden piece is not shown: a move "from an empty square". */}
                    {!(blindVisible && !blindVisible.has(dragState.from)) && renderPieceSvg(dragState.piece)}
                </DragGhost>
            )}

            {/* LEFT COLUMN: "NEW GAME" (A STEPPED WINDOW: TIME CONTROL, OPPONENT SEARCH, BOTS), SEARCH IN PROGRESS,
                BOT OPPONENT, TOURNAMENTS, LOBBY AND LIVE */}
            <div
                className="w-full xl:w-[400px] 2xl:w-[440px] xl:h-full bg-acacia/85 p-3 rounded-xl shadow-heavy flex flex-col gap-2 text-boxwood-light order-2 xl:order-1 shrink-0 xl:overflow-y-auto">

                <GameHallHeader
                    sessionStats={sessionStats}
                    isSoundMuted={sound.muted}
                    onToggleSound={sound.toggle}
                    onFlipBoard={() => setIsManualFlip(prev => !prev)}
                />

                {/* A correspondence game shows its own card here instead of the hall (task 48.36). */}
                {inCorrespondence ? (<Suspense fallback={null}>
                    <CorrespondenceSide view={correspondenceView}>
                        {/* A simul board: the simul's other boards live beside ours (owner request 26.12.2026). */}
                        {correspondenceView?.simul_id && correspondenceId !== null && (
                            <SimulBoards simulId={correspondenceView.simul_id} currentGameId={correspondenceId}
                                         shownFen={correspondenceView.fen} onCurrentMoved={correspondence.reload}/>
                        )}
                    </CorrespondenceSide>
                </Suspense>) : (<>

                <Button variant="primary" size="lg" icon={<Swords size={18}/>} onClick={newGameWindow.open}
                        disabled={gameRunning} data-testid="new-game-open" className="w-full shrink-0">
                    {t('newGame.open')}
                </Button>

                {guest && <GuestNotice text="hall.guestShort" compact/>}

                {/* The player's own activity calendar (owner request 03.12.2026): games by day over the year, today's
                    games and the run of days in a row. Hidden while a game is on so the column serves the game; the key
                    refetches it after every finished game of the session. Below xl (a phone, a narrow window) it goes last
                    in the column (visual pass, step 18): there the column stacks under the board, and the open
                    challenges a player came for sat a whole screen below the calendar. It also steps aside while the
                    player's own challenge waits (owner bug report 16.12.2026): the card and the lobby need the height - and after an
                    arena game, when the column serves the tournament (owner request 19.12.2026). */}
                {!guest && currentUsername && !gameRunning && !isSearching && !challengeSent && !arenaPanelShown && (
                    <div className="order-last xl:order-none" data-testid="hall-activity">
                        <Suspense fallback={null}>
                            <ActivityCalendar key={sessionStats.wins + sessionStats.losses + sessionStats.draws}
                                              username={currentUsername} compact/>
                        </Suspense>
                    </div>
                )}

                {gameId && <PvpGameStatus gameOverResult={gameOverResult} isRatedGame={isRatedGame}/>}

                {isSearching && !newGameShown && (
                    <OwnChallengeCard
                        username={currentUsername}
                        rating={ownLobbyEntry?.rating ?? null}
                        challenge={ownChallenge.card}
                        onCancel={cancelMatchmaking}
                        onPlayBot={() => {
                            void cancelMatchmaking();
                            newGameWindow.open();
                        }}/>
                )}

                {challengeSent && !gameId && (
                    <OwnChallengeCard username={currentUsername} rating={null} challenge={challengeSent}
                                      onCancel={directChallenge.withdrawSent}/>
                )}

                {/* Bot opponent of the current game: name, "thinking...", a remark or a motto. */}
                {activeBotProfile && activeBot && (
                    <BotOpponentNote shortName={activeBotProfile.shortName} motto={activeBotProfile.motto}
                                     thinking={isBotThinking} comment={botComment}/>
                )}

                {/* Tournaments waiting for the player's game: the way back, also after a page reload. */}
                {!inTournamentGame && !boardBusy && <ContinueTournaments/>}

                {/* An arena game shows its tournament here instead of the lobby (owner request 19.12.2026). */}
                {arenaPanelShown && arenaId && (
                    <Suspense fallback={null}>
                        <ArenaGamePanel key={`${arenaId}-${gameId}`} arenaId={arenaId} opponent={myColor === 'white' ? blackPlayer.username : whitePlayer.username}
                                        finished={Boolean(gameOverResult)} onPlaces={arenaView.onPlaces}/>
                    </Suspense>
                )}

                {/* The lobby keeps room for its tabs, filters and at least two rows (owner bug report 16.12.2026: the blocks
                    above squeezed it to one row); if the column cannot hold it all, the column scrolls instead. */}
                {!arenaPanelShown && <div className="flex-1 min-h-[250px] flex flex-col">
                    <LobbyPanel
                        lobbyTab={lobbyTab}
                        onLobbyTabChange={setLobbyTab}
                        queuePlayers={filteredQueue}
                        ownEntry={isSearching ? ownLobbyEntry : null}
                        liveGames={liveGames}
                        isSearching={isSearching}
                        gameId={gameId}
                        gameOverResult={gameOverResult}
                        onAcceptChallenge={guest ? requestSignIn : acceptChallenge}
                        onSpectateGame={guest ? requestSignIn : handleSpectateGame}
                    />
                </div>}

                <ChallengeDialog
                    opponent={directChallenge.asking}
                    timeControl={timeControlPicker}
                    rated={ratedChoice}
                    onRatedChange={setRatedChoice}
                    color={inviteColorPref}
                    onColorChange={setInviteColorPref}
                    onSend={() => {
                        leaveFinishedGame();
                        directChallenge.confirmAsk();
                    }}
                    onCancel={directChallenge.dismissAsk}
                />
                <NewGameDialog
                    open={newGameShown}
                    onClose={newGameWindow.close}
                    onOpponent={(opponent) => setShowInvitePanel(opponent === 'friend')}
                    options={<BlindfoldLevelPicker/>}
                    timeControl={timeControlPicker}
                    human={guest ? <GuestNotice text="hall.guestHuman"/> : (
                        <MatchmakingPanel
                            ratedChoice={ratedChoice}
                            onRatedChoiceChange={setRatedChoice}
                            isSearching={isSearching}
                            onStartMatchmaking={() => {
                                leaveFinishedGame();
                                void startMatchmaking();
                                // The search waits in the hall, not in the window: the player sees the lobby, the other
                                // challenges and their own (owner's remark of 06.12.2026); the card above the lobby cancels it.
                                newGameWindow.close();
                            }}
                            onCancelMatchmaking={cancelMatchmaking}
                            showInvitePanel={showInvitePanel}
                            onToggleInvitePanel={() => setShowInvitePanel(prev => !prev)}
                            inviteColorPref={inviteColorPref}
                            inviteOdds={inviteOdds}
                            onInviteOddsChange={setInviteOdds}
                            inviteVariant={inviteVariant}
                            onInviteVariantChange={setInviteVariant}
                            onInviteColorPrefChange={setInviteColorPref}
                            createdInviteCode={createdInviteCode}
                            inviteCopied={inviteCopied}
                            onCreatePrivateInvite={() => {
                                leaveFinishedGame();
                                handleCreatePrivateInvite();
                            }}
                            onCopyInviteLink={handleCopyInviteLink}
                            onCancelInvite={directChallenge.withdrawInvite}
                        />
                    )}
                    bots={(
                        <BotsChooser
                            view={botsView}
                            onViewChange={setBotsView}
                            guest={guest}
                            ladder={(
                                <Suspense fallback={null}>
                                    <LadderPanel
                                        playDisabled={(!!gameId || !!activeBot) && !gameOverResult}
                                        onStart={handleLadderStart}
                                        control={controlFields(effectiveWhiteBaseMinutes, effectiveIncSeconds)}
                                        onStartingChange={setLadderStarting}
                                        lastOutcome={ladderOutcome}
                                    />
                                </Suspense>
                            )}
                            workshop={(
                                <Suspense fallback={null}>
                                    <PersonalityWorkshop
                                        token={getToken()}
                                        playDisabled={!!gameId && !gameOverResult}
                                        onPlay={(opponent: CustomOpponent, colorPref) => handleStartCustomGame(opponent, colorPref)}
                                        canStartFromPosition={canStartFromPosition}
                                        startFromPosition={startFromPosition}
                                        onStartFromPositionChange={setStartFromPosition}
                                    />
                                </Suspense>
                            )}
                            historical={(
                                <HistoricalBotsPanel
                                    selectedBotId={selectedBotId}
                                    onSelectBot={setSelectedBotId}
                                    selectedBotProfile={selectedBotProfile}
                                    activeBot={activeBot}
                                    activeBotProfile={activeBotProfile}
                                    gameId={gameId}
                                    gameOverResult={gameOverResult}
                                    isBotThinking={isBotThinking}
                                    botComment={botComment ? renderStatus(botComment, t) : null}
                                    onStartBotGame={handleStartBotGame}
                                    canStartFromPosition={canStartFromPosition}
                                    startFromPosition={startFromPosition}
                                    onStartFromPositionChange={setStartFromPosition}
                                    measured={measuredBotRatings}
                                    live={liveBotStrength}
                                    rivals={botRivals}
                                    odds={oddsChoice}
                                    onOddsChange={setOddsChoice}
                                    variant={botVariant}
                                    onVariantChange={setBotVariant}
                                    setupNumber={botSetupNumber}
                                    onSetupNumberChange={setBotSetupNumber}
                                />
                            )}
                        />
                    )}
                />
                </>)}
            </div>

            {/* CENTRE COLUMN: THE CHESS BOARD (AND THE PLAYER BARS ON A NARROW SCREEN) */}
            <div className="xl:h-full flex flex-col items-center justify-center gap-1 order-1 xl:order-2 shrink-0" data-testid="board-column">

                {!barsBeside && topBar}

                {/* CHESS BOARD WITH TOUCH / POINTER EVENTS SUPPORT */}
                <div
                    ref={setBoardContainer}
                    onPointerDown={annotations.handlers.onPointerDown}
                    onPointerUp={annotations.handlers.onPointerUp}
                    onContextMenu={(e) => {
                        e.preventDefault();
                        if (premove || pendingPromotion || selectedSquare) {
                            dropMoveInHand();
                            setSelectedSquare(null);
                        }
                    }}
                    style={{
                        width: `${responsiveBoardPx}px`,
                        height: `${responsiveBoardPx}px`,
                        backgroundColor: activeTheme.border
                    }}
                    className={`rounded-xl shadow-heavy relative select-none touch-none group/board shrink-0 ${isResizing ? 'transition-none ring-2 ring-amber-500/60' : 'transition-colors'}`}
                >
                    {/* The connection state over the board during a live or spectated game (task 36.7). */}
                    <ConnectionBadge active={Boolean(gameId || spectatingGameId) && !gameOverResult}/>
                    <BoardTextureLayer theme={activeTheme} where="frame"/>

                    {botPaused && <BotPausedOverlay onResume={() => setBotPaused(false)}/>}

                    {pendingPromotion && (
                        <PromotionDialog
                            pendingPromotion={pendingPromotion}
                            displayedFiles={displayedFiles}
                            displayedRanks={displayedRanks}
                            renderPieceSvg={renderPieceSvg}
                            onSelect={handlePromotionSelect}
                            onCancel={() => setPendingPromotion(null)}
                        />
                    )}

                    {/* translate="no": square letters and pieces are not text to translate (see PlayerInfoBar). */}
                    <div role="group" aria-label={t('a11y.board')} translate="no"
                        className="grid grid-cols-8 grid-rows-8 w-full h-full relative z-10 rounded-xl overflow-hidden">
                        {xrayAvailable && xray.modes.size > 0 && (
                            <XrayOverlay fen={currentGame.fen()} flipped={isBoardFlipped} modes={xray.modes}
                                         selectedSquare={selectedSquare}
                                         side={xray.forOpponent ? (xraySide === 'w' ? 'b' : 'w') : xraySide}/>
                        )}
                        {viewIndex === -1 && (
                            <CoachArrowsOverlay arrows={coachArrows(coach.explanation ?? coach.advice)}
                                                highlights={[...coachHighlights(coach.explanation ?? coach.advice)]}
                                                flipped={isBoardFlipped} idPrefix="play-coach"/>
                        )}
                        <AnnotationsOverlay arrows={annotations.arrows} squares={annotations.squares}
                                            flipped={isBoardFlipped} idPrefix="play-notes"/>
                        {lastMove && boardPrefs.lastMove !== 'highlight' && (
                            <LastMoveArrow from={lastMove.from} to={lastMove.to} flipped={isBoardFlipped}/>
                        )}
                        {displayedRanks.map((rank) =>
                            displayedFiles.map((file) => {
                                const rIdx = RANKS.indexOf(rank);
                                const fIdx = FILES.indexOf(file);
                                const squareId = `${file}${rank}`;
                                const isDark = isDarkSquare(squareId);

                                const piece = boardState[rIdx][fIdx];

                                const marks = squareMarks(squareId, squareMarkContext);
                                const pickable = Boolean(piece) && mayPickUp({
                                    pieceColor: piece?.color ?? '', live: viewIndex === -1 && !gameOverResult && !spectatingGameId
                                        && (!inCorrespondence || correspondenceMayMove),
                                    opponentGame, myColor, turn: currentGame.turn(),
                                });
                                // Opponent move animation: the piece already stands on its square and slides there from the old one
                                // (an offset in squares), so the board squares always show the real position.
                                const slide = slideOffset(moveAnim, squareId, isBoardFlipped);

                                return (
                                    <div
                                        key={squareId}
                                        data-square={squareId}
                                        {...boardKeys.squareProps(squareId)}
                                        aria-pressed={marks.selected}
                                        aria-label={squareLabel(squareId, piece, t as Translate,
                                            Boolean(blindVisible && !blindVisible.has(squareId)))}
                                        onClick={() => handleSquareClick(squareId)}
                                        style={{
                                            backgroundColor: isDark ? activeTheme.dark : activeTheme.light
                                        }}
                                        className="w-full h-full flex items-center justify-center relative cursor-pointer transition-colors duration-75 board-square"
                                    >
                                        <BoardTextureLayer theme={activeTheme} where="square" isDark={isDark}/>

                                        {marks.lastMoveShade && (
                                            <div className="absolute inset-0 z-10 pointer-events-none" style={{backgroundColor: lastMoveColor(activeTheme)}}/>
                                        )}

                                        {marks.premove && (
                                            <div
                                                className="absolute inset-0 bg-rose-500/45 ring-2 ring-inset ring-rose-300/80 z-10 pointer-events-none"/>
                                        )}

                                        {marks.selected && (
                                            <div
                                                className="absolute inset-0 bg-amber-400/50 ring-2 ring-inset ring-amber-300/80 z-10 pointer-events-none"/>
                                        )}

                                        {marks.dropTarget && (
                                            <div data-testid="drag-target"
                                                 className="absolute inset-0 ring-4 ring-inset ring-white/70 z-10 pointer-events-none"/>
                                        )}

                                        {marks.target && (
                                            piece ? (
                                                <div data-move-target=""
                                                    className="absolute inset-0 rounded-full border-[5px] border-black/25 z-30 pointer-events-none m-1"/>
                                            ) : (
                                                <div data-move-target=""
                                                    className="w-3.5 h-3.5 rounded-full bg-black/25 z-30 pointer-events-none"/>
                                            )
                                        )}

                                        {piece && !marks.dragged && (
                                            <div
                                                onPointerDown={(e) => {
                                                    if (e.pointerType === 'mouse' && e.button !== 0) return;
                                                    // "Clicks only" (task 18.4): no dragging, a move is a click on the piece and on the square.
                                                    if (boardPrefs.moveInput === 'click') return;
                                                    // Not on a past move or a finished game, not by a spectator (someone else's board), and only
                                                    // one's own pieces in a game, the side to move's on the free board (mayPickUp).
                                                    if (!pickable) return;

                                                    e.stopPropagation();
                                                    if (turnColor(currentGame) === myColor) {
                                                        moveStartTime.current = performance.now();
                                                    }
                                                    pressOnSelectedRef.current = selectedSquare === squareId;
                                                    setSelectedSquare(squareId);
                                                    setDragState({
                                                        from: squareId,
                                                        piece,
                                                        x: e.clientX,
                                                        y: e.clientY
                                                    });
                                                }}
                                                data-testid={slide ? 'move-animation' : undefined}
                                                style={slide ? {
                                                    transform: slide.go ? 'translate(0, 0)' : `translate(${slide.dx * 100}%, ${slide.dy * 100}%)`,
                                                    transition: slide.go ? 'transform 200ms ease-out' : 'none',
                                                    zIndex: 40,
                                                } : undefined}
                                                data-hidden={blindVisible && !blindVisible.has(squareId) ? 'true' : undefined}
                                                className={`relative w-full h-full p-[1.5%] z-20 transition-transform duration-75 ${blindVisible && !blindVisible.has(squareId) ? 'opacity-0' : ''} ${
                                                    pickable ? 'cursor-grab active:cursor-grabbing hover:scale-[1.03]' : ''
                                                }`}
                                            >
                                                {renderPieceSvg(piece)}
                                            </div>
                                        )}

                                        <SquareCoordinates file={file} rank={rank} files={displayedFiles} ranks={displayedRanks}
                                                           isDark={isDark} theme={activeTheme}/>
                                    </div>
                                );
                            })
                        )}
                    </div>

                    {isResizing && (
                        <div
                            className="absolute bottom-5 right-5 z-40 px-2.5 py-1 rounded bg-black/85 border border-amber-500/60 text-amber-300 font-mono text-xs font-bold shadow-lg pointer-events-none">
                            {Math.round(responsiveBoardPx)} × {Math.round(responsiveBoardPx)} px
                        </div>
                    )}

                    <div
                        onPointerDown={handleResizePointerDown}
                        onDoubleClick={handleResizeDoubleClick}
                        title={t('hall.resizeHint')}
                        // Just outside the board's corner, not over the corner square: there it caught the press meant for
                        // the piece on that square (production 06.12.2026, a 280 px board). Hidden on touch screens, where the
                        // board already fits the screen and a finger on the corner should take the piece.
                        className={`absolute -bottom-2.5 -right-2.5 w-5 h-5 z-40 cursor-nwse-resize flex items-center justify-center rounded-full bg-black/60 transition-opacity [@media(pointer:coarse)]:hidden ${
                            isResizing
                                ? 'opacity-100 text-amber-400'
                                : 'opacity-50 group-hover/board:opacity-90 hover:opacity-100! text-amber-200/80 hover:text-amber-300'
                        }`}
                    >
                        <svg
                            viewBox="0 0 16 16"
                            className="w-3.5 h-3.5 drop-shadow-[0_1px_2px_rgba(0,0,0,0.9)]"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2"
                            strokeLinecap="round"
                        >
                            <line x1="14" y1="4" x2="4" y2="14"/>
                            <line x1="14" y1="9" x2="9" y2="14"/>
                            <line x1="14" y1="14" x2="14" y2="14"/>
                        </svg>
                    </div>
                </div>

                {!barsBeside && bottomBar}

            </div>

            {/* RIGHT COLUMN: MOVE LOG, APPEARANCE, STATUS, CHAT, RESULT, COACH, X-RAY AND GAME CONTROL -
                by the tabs "Moves / Chat / Coach / X-ray" (sideTabs above). On a wide screen the player bars are its first
                and last rows, level with the top and the bottom edge of the board.
                On a wide screen the column height follows the window; what does not fit between the bars scrolls. */}
            <div
                data-testid="side-column"
                className="w-full xl:w-[390px] 2xl:w-[430px] xl:h-full bg-acacia/85 p-3 rounded-xl shadow-heavy flex flex-col gap-2 text-boxwood-light order-3 shrink-0 xl:overflow-hidden relative">

                {barsBeside && topBar}

                {/* Everything between the player bars scrolls on its own: the bars and their clocks stay in view. */}
                <div className="flex-1 min-h-0 flex flex-col gap-2 xl:overflow-y-auto">
                    {/* Tabs and the appearance swatch in one row (29.11: the "Move list / Free board" title above them repeated
                        what the tabs and the player bars already say). */}
                    <div className="flex items-center gap-1.5 shrink-0">
                        {sideTabs.length > 1 && (
                            <div className="flex-1 min-w-0">
                                <SegmentedControl<SideTab> label={t('board.tabs.label')} value={shownTab} onChange={selectTab}
                                                          stretch testIdPrefix="side-tab"
                                                          options={sideTabs.map((id) => {
                                                              const Icon = SIDE_TAB_ICONS[id];
                                                              return {
                                                                  id, icon: <Icon size={14} aria-hidden/>,
                                                                  label: id === 'chat' && chatUnread > 0
                                                                      ? `${t('board.tabs.chat')} (${chatUnread})` : t(`board.tabs.${id}`),
                                                              };
                                                          })}/>
                            </div>
                        )}
                        <div className="ml-auto shrink-0" ref={appearanceDropdownRef}>
                            <AppearancePickerDropdown
                                isOpen={showAppearanceDropdown}
                                onToggleOpen={() => setShowAppearanceDropdown(prev => !prev)}
                                onClose={() => setShowAppearanceDropdown(false)}
                                activeTheme={activeTheme}
                                pieceSetKey={pieceSetKey}
                                activePieceSetName={activePieceSet.name}
                                onPieceSetChange={boardLook.choosePieceSet}
                                onThemeChange={boardLook.chooseTheme}
                                boardSize={boardSize}
                                responsiveBoardPx={Math.round(responsiveBoardPx)}
                                onBoardSizeChange={handleBoardSizeChange}
                            />
                        </div>
                    </div>

                    {/* The game's end and a draw offer are spoken at once (task 36.9): an always-mounted live region
                        around the banner; empty, it cancels its own gap so nothing moves. */}
                    {opponentGone && <OpponentGonePanel gone={opponentGone} onClaim={claimAbandoned}/>}
                    <div aria-live="assertive" aria-atomic="true" data-testid="board-status-live" className="shrink-0 empty:-mt-2">
                        {drawOfferStatus && (
                            <BoardStatusBanner status={drawOfferStatus}
                                               earlyDrawMoves={drawWouldScoreNothing(history.length, earlyDrawPlies) ? earlyDrawMoves(earlyDrawPlies) : null}
                                               onAcceptDraw={acceptDraw} onDeclineDraw={declineDraw}/>
                        )}
                    </div>

                    {/* The premove bar lies over the top of the panel below it (the move list or the chat) and takes no
                        place of its own: setting and playing a premove does not move the list, and no blank strip is
                        kept for it while there is none (owner request 19.12: every list gets the whole height). The
                        zero-height holder cancels its own gap; the list scrolls to the newest move at the bottom, so
                        the bar covers only old moves. */}
                    {premove && <PremoveBar premoves={premoves} onCancel={() => setPremove(null)}/>}

                    <div {...tabPanel('moves')}>
                    {!spectatingGameId && (
                        <BlindfoldPanel inGame={liveGame}
                                        myTurn={liveGame && viewIndex === -1 && turnColor(currentGame) === myColor}
                                        onMoveInput={(text) => {
                                            const move = parseMoveInput(game.moves({verbose: true}), text);
                                            if (!move) return false;
                                            executeMove(move.from, move.to, move.promotion as PromotionPiece | undefined);
                                            return true;
                                        }}/>
                    )}
                    {!(blind.hideMoves && blind.level > 0 && liveGame) && <MoveList
                        movePairs={movePairs}
                        activeMoveIndex={activeMoveIndex}
                        viewIndex={viewIndex}
                        historyLength={history.length}
                        hasActiveSession={gameOnBoard}
                        scrollRef={notationScrollRef}
                        onSelectMove={moveNavigation.pick}
                        onReturnToLive={() => setViewIndex(-1)}
                    />}

                    <BoardNavigationControls
                        historyLength={history.length}
                        viewIndex={viewIndex}
                        onFirst={moveNavigation.first}
                        onBack={moveNavigation.back}
                        onForward={moveNavigation.forward}
                        onLast={moveNavigation.last}
                        toolsOpen={boardToolsOpen}
                        onToggleTools={() => setBoardToolsOpen((open) => !open)}
                    />
                    {boardToolsOpen && (
                        <div data-testid="board-tools" className="shrink-0 flex flex-col gap-2 bg-acacia-dark/60 p-2 rounded-lg">
                            {isSandbox && (
                                <Suspense fallback={null}>
                                    <SandboxTools historyLength={history.length} hasCustomPosition={startFen !== null}
                                                  onLoadFen={handleLoadFen} onReset={handleResetSandbox}/>
                                </Suspense>
                            )}
                            <PositionWords board={boardState} blind={Boolean(blindVisible)}/>
                        </div>
                    )}

                    {gameOverResult && gameId && arenaId && !spectatingGameId && (
                        <Suspense fallback={null}>
                            <ArenaReturnButton key={gameId} arenaId={arenaId} autoReturn={arenaView.autoReturn}/>
                        </Suspense>
                    )}
                    {gameOverResult && tournamentBar}
                    {!spectatingGameId && gameOverResult && controlsPanel}


                    {activeBot && gameOverResult && savedBotGameId && (
                        <GameSummaryPanel
                            gameId={savedBotGameId}
                            playerColor={myColor}
                            recommendation={recommendation}
                            onPlayRecommended={handlePlayRecommended}
                        />
                    )}
                    {/* Game result against a human: the review and "Club coach" cards after the game ends; a cancelled
                        game has no moves, and a spectator does not need the result. */}
                    {gameId && gameOverResult && gameOverResult !== '*' && !spectatingGameId && (
                        <GameSummaryPanel gameId={gameId} playerColor={myColor} recommendation={null}
                                          ratingChange={pvpRatingChange}/>
                    )}



                    {!gameOverResult && tournamentBar}
                    {!spectatingGameId && !gameOverResult && controlsPanel}
                    </div>

                    <div {...tabPanel('chat')}>
                    {(gameId || spectatingGameId) && (
                        <GameChatPanel
                            messages={chatMessages}
                            chatInput={chatInput}
                            onChatInputChange={setChatInput}
                            onSendMessage={handleSendChatMessage}
                            onSendPreset={handleSendChatPreset}
                            isSpectator={!!spectatingGameId}
                            onLeaveSpectate={handleLeaveSpectate}
                            myName={currentUsername}
                            gameId={gameId || spectatingGameId}
                            fill={shownTab === 'chat'}
                        />
                    )}
                    </div>
                    <div {...tabPanel('coach')}>
                    {!gameId && !spectatingGameId && (
                        <CoachPanel
                            coach={coach}
                            locked={helpLocked}
                            inBotGame={Boolean(activeBot) && !gameOverResult}
                            canAdvise={canAskCoach({
                                live: viewIndex === -1, finished: Boolean(gameOverResult) || game.isGameOver(),
                                warningShown: coach.pending?.status === 'warning', botGame: Boolean(activeBot),
                                myTurn: turnColor(game) === myColor,
                            })}
                            onAdvice={handleCoachAdvice}
                            onTakeBack={handleCoachTakeBack}
                            auxOpen={auxOpen}
                            onToggleAux={() => setAuxOpen((open) => !open)}
                        >
                            <AuxBoard key={auxOpen ? 'aux-open' : 'aux-closed'} fen={game.fen()} flipped={isBoardFlipped}
                                      lightColor={activeTheme.light} darkColor={activeTheme.dark}
                                      renderPiece={renderPieceSvg} onClose={() => setAuxOpen(false)}
                                      xrayModes={xrayAvailable ? xray.modes : undefined} xrayForOpponent={xray.forOpponent}/>
                        </CoachPanel>
                    )}
                    </div>
                    <div {...tabPanel('xray')}>
                    {xrayAvailable && <XrayPanel settings={xray} canSelect={!spectatingGameId}/>}
                    </div>

                    {/* Moves in words for screen readers (task 26.3). Outside the tabs: the live region must stay mounted
                        whichever tab is open. The position in words is in the "..." tools under the move list. */}
                    <MoveAnnouncer lastMove={history.length ? history[history.length - 1] : null}/>
                </div>

                {barsBeside && bottomBar}

            </div>

        </div>
    );
}

