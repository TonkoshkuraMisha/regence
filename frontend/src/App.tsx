// --- FILE: frontend/src/App.tsx ---
// Application shell: the header (sections, language, player search, notifications, messages, profile menu; a guest has a settings menu
// instead, with "About" and "Report a problem", which a signed-in player finds in the profile menu), the sign-in window and all
// site routes (<Routes> at the end of the file). On load it restores sign-in by the refresh cookie
// (services/authToken.ts) and waits for that no longer than SESSION_RESTORE_WAIT_MS; the profile (/profile/me) sets the interface
// language, the theme set and the avatar. Section pages are in components/<section>/; a new page is added here
// as a route and, if it has no parameters, to the ROUTES list of the layout check (e2e/layout.e2e.ts).

import {useSingleScreen} from './components/nav/singleScreen';
import {lazy, Suspense, useCallback, useState, useRef, useEffect, useSyncExternalStore} from 'react';
import type {ReactNode} from 'react';
import {Routes, Route, useNavigate, Link, useLocation, Navigate, useParams} from 'react-router-dom';
import {ServerDrainBanner} from './components/ServerDrainBanner';
import {MaintenanceBanner} from './components/MaintenanceBanner';
import {OAUTH_ERROR_PARAM, OAUTH_LINKED_PARAM, OAUTH_PROVIDER_PARAM, OAUTH_SIGNUP_PARAM, PROVIDER_NAMES, parseProvider} from './services/oauthParams';
import type {SignInProvider} from './services/oauthParams';
import {serverErrorMessage} from './services/apiErrors';
import {SIGN_IN_REQUEST_EVENT} from './services/signInRequest';
import {PageErrorBoundary} from './components/PageErrorBoundary';
import {moderationApi} from './services/moderation';
import {useSiteConfig} from './services/beta';
import {NotificationBell, PlayerSearch} from './components/social/SocialHeader';
import {MainNav} from './components/nav/MainNav';
import {apiResponse, pingServer} from './services/http';
import {gameSocket} from './services/gameSocket';
import * as auth from './services/authToken';
import {isLearningPath, setCheckSounds} from './services/soundEngine';

import {Bug, Gavel, LogIn, LogOut, MessageSquare, Scale, Settings as SettingsIcon, User} from 'lucide-react';
import {isLanguage, uiMessage, useI18n} from './i18n';
import type {UiMessage} from './i18n';
import {isTranslationHelperOn, saveProfileSettings, setTranslationHelper, subscribeTranslationHelper} from './services/profileSettings';
import {setKidModeOn, useKidMode} from './services/kidMode';
import {applyPreset, findPreset, getSavedPresetId} from './config/themePresets';
import {PlayerAvatar} from './components/PlayerAvatar';
import {LogoEmblem, LogoWordmark} from './components/brand/Logo';
import {loadUnlocks} from './config/unlocks';
import LanguageSwitcher from './components/LanguageSwitcher';
import {quietFailure, showFailure} from './services/failures';
import {FailureToasts} from './components/ui/FailureToasts';
import {ConfirmHost} from './components/ui/ConfirmHost';
import {lazyWindow} from './components/ui/lazyWindow';
import {dropPushSubscription} from './services/push';
import {BackBar, BackProvider} from './components/nav/BackBar';
import {ActiveGameBar} from './components/nav/ActiveGameBar';
import {TournamentTabs} from './components/nav/TournamentTabs';
import {useDocumentTitle} from './components/nav/useDocumentTitle';
import {PageHead} from './components/nav/PageHead';
import {everyWhileVisible} from './hooks/useTick';
import {useClickOutside} from './hooks/useClickOutside';
import {NotFoundPage} from './components/NotFoundPage';

// Pages are separate chunks (task 36.6, standard section 8: first load under ~3 s on a phone): a page is
// downloaded when it is opened; the header and the menu stay in the first bundle, and since task 48.10 the board is a
// chunk of its own too (loadChessboard below).
// Windows that are not needed to show the first page (task 48.10): off the first load. The sign-in window is fetched as
// soon as the browser is idle for a guest (preloadSignIn below), so it still opens at once. Each is a lazyWindow
// (task 39.69): a chunk that fails to download becomes a message with "Try again", never a blank client.
const loadAuthModal = () => import('./components/AuthModal');
const AuthModal = lazyWindow(loadAuthModal, 'onClose');
const GoogleSignupModal = lazyWindow(
    () => import('./components/auth/GoogleSignupModal').then((m) => ({default: m.GoogleSignupModal})), 'onClose');
const TermsUpdateModal = lazyWindow(
    () => import('./components/auth/TermsUpdateModal').then((m) => ({default: m.TermsUpdateModal})));
const ReportProblem = lazyWindow(
    () => import('./components/beta/ReportProblem').then((m) => ({default: m.ReportProblem})), 'onClose');

/** Runs work when the browser is idle (or after IDLE_FALLBACK_MS where requestIdleCallback is missing); returns a cancel. */
const IDLE_FALLBACK_MS = 2000;
function whenIdle(work: () => void): () => void {
    if (typeof window.requestIdleCallback === 'function') {
        const id = window.requestIdleCallback(work);
        return () => window.cancelIdleCallback(id);
    }
    const id = window.setTimeout(work, IDLE_FALLBACK_MS);
    return () => window.clearTimeout(id);
}

// The translation helper loads only once a player turns it on (task 39.195 made room in the first load this way).
const TranslationHelper = lazyWindow(() => import('./components/social/TranslationHelper')
    .then((m) => ({default: m.TranslationHelper})));
// The board - the lobby, bots and the live game, the largest part of the client - is a chunk of its own as well (task
// 48.10): a page without a board does not download it on first load. Opened on the board's own addresses (BOARD_PATH),
// the client starts its download on the first render, alongside the restore of sign-in that every page waits for; any
// other first page fetches it once that page is shown and the browser is idle (App below).
const loadChessboard = () => import('./components/Chessboard');
const Chessboard = lazy(loadChessboard);
// The addresses that open the board: the home page and an invitation link (/challenge/:inviteCode).
const BOARD_PATH = /^\/(challenge\/[^/]+\/?)?$/;

/**
 * Says that the first page's own content is on screen (task 48.10). Rendered inside the routes' Suspense, it commits only
 * once the page's chunk has loaded, so what is fetched for later - the board, the sign-in window - waits until then
 * instead of sharing a phone's slow network with the page the player opened.
 */
function PageShown({onShown}: { onShown: () => void }) {
    useEffect(onShown, [onShown]);
    return null;
}
const Profile = lazy(() => import('./components/Profile'));
const GameViewer = lazy(() => import('./components/GameViewer'));
const SiteGameRoute = lazy(() => import('./components/SiteGameRoute').then((m) => ({default: m.SiteGameRoute})));
const ChampionGames = lazy(() => import('./components/ChampionGames'));
const Leaderboard = lazy(() => import('./components/Leaderboard'));
const About = lazy(() => import('./components/About'));
const Settings = lazy(() => import('./components/Settings'));
const ResetPasswordPage = lazy(() => import('./components/EmailLinkPages').then((m) => ({default: m.ResetPasswordPage})));
const GuardianCodePage = lazy(() => import('./components/EmailLinkPages').then((m) => ({default: m.GuardianCodePage})));
const VerifyEmailPage = lazy(() => import('./components/EmailLinkPages').then((m) => ({default: m.VerifyEmailPage})));
const PuzzlesPage = lazy(() => import('./components/puzzles/PuzzlesPage'));
const LearnPage = lazy(() => import('./components/learn/LearnPage').then((m) => ({default: m.LearnPage})));
const LessonPage = lazy(() => import('./components/learn/LearnPage').then((m) => ({default: m.LessonPage})));
const GuessPage = lazy(() => import('./components/guess/GuessPage').then((m) => ({default: m.GuessPage})));
const BasicsPage = lazy(() => import('./components/learn/BasicsPage').then((m) => ({default: m.BasicsPage})));
const BasicsSectionPage = lazy(() => import('./components/learn/BasicsPage').then((m) => ({default: m.BasicsSectionPage})));
const BasicsCertificatePage = lazy(() => import('./components/learn/BasicsCertificate').then((m) => ({default: m.BasicsCertificatePage})));
const MateConstructionPage = lazy(() => import('./components/learn/MateCourse').then((m) => ({default: m.MateConstructionPage})));
const MateCoursePage = lazy(() => import('./components/learn/MateCourse').then((m) => ({default: m.MateCoursePage})));
const PuzzleBooksPage = lazy(() => import('./components/puzzles/PuzzleBooks').then((m) => ({default: m.PuzzleBooksPage})));
const PuzzleBookPage = lazy(() => import('./components/puzzles/PuzzleBooks').then((m) => ({default: m.PuzzleBookPage})));
const MateExamPage = lazy(() => import('./components/learn/MateCourse').then((m) => ({default: m.MateExamPage})));
const ClassicGamePage = lazy(() => import('./components/learn/ClassicsPage').then((m) => ({default: m.ClassicGamePage})));
const ClassicsPage = lazy(() => import('./components/learn/ClassicsPage').then((m) => ({default: m.ClassicsPage})));
const GlossaryPage = lazy(() => import('./components/learn/GlossaryPage').then((m) => ({default: m.GlossaryPage})));
const EndgamesPage = lazy(() => import('./components/learn/EndgameTrainer').then((m) => ({default: m.EndgamesPage})));
const EndgameTrainerPage = lazy(() => import('./components/learn/EndgameTrainer').then((m) => ({default: m.EndgameTrainerPage})));
const ToolsPage = lazy(() => import('./components/tools/ToolsPage').then((m) => ({default: m.ToolsPage})));
const LegendsPage = lazy(() => import('./components/learn/LegendsPage').then((m) => ({default: m.LegendsPage})));
const WatchPage = lazy(() => import('./components/watch/WatchPage').then((m) => ({default: m.WatchPage})));
const CorrespondencePage = lazy(() => import('./components/correspondence/CorrespondencePage').then((m) => ({default: m.CorrespondencePage})));
const SupportPage = lazy(() => import('./components/SupportPage').then((m) => ({default: m.SupportPage})));
const SimulPage = lazy(() => import('./components/simuls/SimulPage').then((m) => ({default: m.SimulPage})));
const SimulsPage = lazy(() => import('./components/simuls/SimulsPage').then((m) => ({default: m.SimulsPage})));
const ClubJoinPage = lazy(() => import('./components/clubs/ClubJoinPage').then((m) => ({default: m.ClubJoinPage})));
const ClubGuardianPage = lazy(() => import('./components/clubs/ClubGuardianPage').then((m) => ({default: m.ClubGuardianPage})));
const ClubTableConsentPage = lazy(() => import('./components/clubs/ClubTableConsentPage').then((m) => ({default: m.ClubTableConsentPage})));
const ClubPage = lazy(() => import('./components/clubs/ClubPage').then((m) => ({default: m.ClubPage})));
const ClubsPage = lazy(() => import('./components/clubs/ClubsPage').then((m) => ({default: m.ClubsPage})));
const ImportPage = lazy(() => import('./components/gameImport/ImportPage').then((m) => ({default: m.ImportPage})));
const TransparencyPage = lazy(() => import('./components/TransparencyPage').then((m) => ({default: m.TransparencyPage})));
const PrivacyPage = lazy(() => import('./components/PrivacyPage').then((m) => ({default: m.PrivacyPage})));
const HelpPage = lazy(() => import('./components/HelpPage').then((m) => ({default: m.HelpPage})));
const AccessibilityPage = lazy(() => import('./components/AccessibilityPage').then((m) => ({default: m.AccessibilityPage})));
const TermsPage = lazy(() => import('./components/TermsPage').then((m) => ({default: m.TermsPage})));
const ArenaPage = lazy(() => import('./components/arena/ArenaPages').then((m) => ({default: m.ArenaPage})));
const ArenasPage = lazy(() => import('./components/arena/ArenaPages').then((m) => ({default: m.ArenasPage})));
// Custom tournaments (sprint 47): the menu shows them while the server's CUSTOM_EVENTS_ENABLED switch is on (the default since 15.12.2026; GET /beta/config).
const EventsPage = lazy(() => import('./components/events/EventPages').then((m) => ({default: m.EventsPage})));
const EventPage = lazy(() => import('./components/events/EventPages').then((m) => ({default: m.EventPage})));
const EventWizard = lazy(() => import('./components/events/EventWizard').then((m) => ({default: m.EventWizard})));
const ConferencesPage = lazy(() => import('./components/arena/ConferencesPage').then((m) => ({default: m.ConferencesPage})));
const TeamsPage = lazy(() => import('./components/social/TeamsPage').then((m) => ({default: m.TeamsPage})));
const StudyLobby = lazy(() => import('./components/study/StudyPages').then((m) => ({default: m.StudyLobby})));
const StudyRoomPage = lazy(() => import('./components/study/StudyPages').then((m) => ({default: m.StudyRoomPage})));
const ModerationPage = lazy(() => import('./components/social/ModerationPage').then((m) => ({default: m.ModerationPage})));
const MessagesPage = lazy(() => import('./components/social/MessagesPage').then((m) => ({default: m.MessagesPage})));
const FeedPage = lazy(() => import('./components/social/FeedPage').then((m) => ({default: m.FeedPage})));
const FriendsPage = lazy(() => import('./components/social/FriendsPage').then((m) => ({default: m.FriendsPage})));
const PostPage = lazy(() => import('./components/social/FeedPage').then((m) => ({default: m.PostPage})));
const CommunityRulesPage = lazy(() => import('./components/social/Civility').then((m) => ({default: m.CommunityRulesPage})));
const DesignGallery = lazy(() => import('./components/DesignGallery').then((m) => ({default: m.DesignGallery})));
const MiniGamePage = lazy(() => import('./components/trainers/MiniGames').then((m) => ({default: m.MiniGamePage})));
const MiniGamesPage = lazy(() => import('./components/trainers/MiniGames').then((m) => ({default: m.MiniGamesPage})));
const MiniGameRoomPage = lazy(() => import('./components/trainers/MiniGameRoom').then((m) => ({default: m.MiniGameRoomPage})));
const Chess960Archive = lazy(() => import('./components/chess960/Chess960Archive').then((m) => ({default: m.Chess960Archive})));
const WorkoutPage = lazy(() => import('./components/WorkoutPage').then((m) => ({default: m.WorkoutPage})));
const ExamPage = lazy(() => import('./components/ExamPage').then((m) => ({default: m.ExamPage})));
const ProgramPage = lazy(() => import('./components/ProgramsPage').then((m) => ({default: m.ProgramPage})));
const ProgramsPage = lazy(() => import('./components/ProgramsPage').then((m) => ({default: m.ProgramsPage})));
const SupercoursePage = lazy(() => import('./components/learn/SupercoursePage').then((m) => ({default: m.SupercoursePage})));
const RepertoireEditorPage = lazy(() => import('./components/repertoire/RepertoirePages').then((m) => ({default: m.RepertoireEditorPage})));
const RepertoireListPage = lazy(() => import('./components/repertoire/RepertoirePages').then((m) => ({default: m.RepertoireListPage})));
const LibraryPage = lazy(() => import('./components/library/LibraryPage').then((m) => ({default: m.LibraryPage})));
const RepertoireDrillPage = lazy(() => import('./components/repertoire/RepertoireDrill').then((m) => ({default: m.RepertoireDrillPage})));
const TrainerPage = lazy(() => import('./components/trainers/TrainersPage').then((m) => ({default: m.TrainerPage})));
const TrainersPage = lazy(() => import('./components/trainers/TrainersPage').then((m) => ({default: m.TrainersPage})));
const MatingTechniquePage = lazy(() => import('./components/trainers/MatingTechnique').then((m) => ({default: m.MatingTechniquePage})));
const MatingTrainerPage = lazy(() => import('./components/trainers/MatingTechnique').then((m) => ({default: m.MatingTrainerPage})));
const TournamentView = lazy(() => import('./components/tournaments/TournamentsPage').then((m) => ({default: m.TournamentView})));
const TournamentsPage = lazy(() => import('./components/tournaments/TournamentsPage').then((m) => ({default: m.TournamentsPage})));
const TimeMachinePage = lazy(() => import('./components/tournaments/TimeMachine').then((m) => ({default: m.TimeMachinePage})));
const MastersPage = lazy(() => import('./components/tournaments/MastersPage').then((m) => ({default: m.MastersPage})));

interface UserProfile {
    id: number;
    username: string;
    bullet_rating: number;
    blitz_rating: number;
    rapid_rating: number;
    classical_rating: number;
    is_cheater: boolean;
    /** Categories with a provisional rating (task 17.8): fewer than 30 games. */
    provisional?: string[];
    /** Languages (task 17.7): the language from the profile and the "translation helper" mode. */
    language?: string | null;
    translation_helper?: boolean;
    /** Theme set (task 18.3). */
    theme_preset?: string | null;
    /** Avatar from the own set (task 18.4). */
    avatar?: string | null;
    /** Kid mode (task 23.1): no free-text chat, messages or feed. */
    kid_mode?: boolean;
    /** A newer edition of the terms awaits the player's answer (task 36.4), and that edition. */
    consent_outdated?: boolean;
    terms_version?: string;
}

/** Pages where the "new edition of the terms" window is not shown: the documents and the settings (to delete instead). */
const TERMS_WINDOW_FREE_PATHS = new Set(['/terms', '/rules', '/privacy', '/settings']);

/** How long to wait for sign-in restoration before showing the page without it. */
export const SESSION_RESTORE_WAIT_MS = 3000;

/**
 * The main board's key: the player, not the token string (review of 11.12.2026). The board is recreated on sign-in,
 * sign-out and a change of player; a refreshed token of the same player (every ~14 minutes and on waking up) used to
 * remount it mid-game, losing a premove, the selection, the chat draft and the analysis.
 */
/** A correspondence game or a simul board on the main board (task 48.36): a board of its own per game. */
function CorrespondenceBoard({token}: {token: string | null}) {
    const {id} = useParams();
    const gameId = Number(id);
    if (!Number.isInteger(gameId) || gameId <= 0) return <Navigate to="/correspondence" replace/>;
    return <Chessboard key={`${boardKey(token)}-${gameId}`} correspondenceId={gameId}/>;
}

export function boardKey(token: string | null): string {
    return auth.tokenSubject(token) ?? (token ? 'signed-in' : 'guest');
}

export default function App() {
    const {t, language, setLanguage} = useI18n();
    // The token is in memory (services/authToken): on load sign-in is restored by the httpOnly cookie (task 17.5).
    const [token, setToken] = useState<string | null>(() => auth.getToken());
    const translationHelperOn = useSyncExternalStore(subscribeTranslationHelper, isTranslationHelperOn, isTranslationHelperOn);
    // Pages are rendered after the first attempt to restore sign-in (cookie -> token). Otherwise, on a direct visit and on
    // a page refresh, they requested data before the token appeared and got 401: "Time Machine"
    // showed "Failed to load tournaments", the tournament page showed an error, the tournament list stayed empty.
    const [sessionChecked, setSessionChecked] = useState<boolean>(() => auth.getToken() !== null);
    // The first page's own content is on screen (PageShown inside the routes' Suspense): from then on the chunks a later
    // step needs are fetched while the browser is idle (task 48.10).
    const [pageShown, setPageShown] = useState(false);
    const markPageShown = useCallback(() => setPageShown(true), []);
    // A guest will likely sign in: the sign-in window is fetched once the page is shown and the browser is idle (task 48.10).
    // A failed fetch is harmless here - opening the window loads it again - so it is only logged: as an unhandled rejection
    // it would make installStaleBundleReload reload the guest's page in the middle of whatever they do (task 39.69), and
    // since task 39.176 nothing else reloads for a failure that is handled (services/staleBundle.ts).
    useEffect(() => (token || !pageShown ? undefined : whenIdle(() => {
        loadAuthModal().catch(quietFailure('sign-in window preload'));
    })), [token, pageShown]);
    const [userProfile, setUserProfile] = useState<UserProfile | null>(null);
    const [profileRetry, setProfileRetry] = useState(0);

    const [isProfileOpen, setIsProfileOpen] = useState(false);
    // Kid mode hides the feed and messages in the menu (the server refuses them anyway).
    const kidMode = useKidMode();
    // The language is stored in the profile (task 17.7): on sign-in the profile language is applied (so it moves between devices),
    // if the profile has none yet, the current one is written there; after that every language change is saved on the server.
    const languageSyncedFor = useRef<number | null>(null);
    useEffect(() => {
        if (!token || !userProfile) {
            languageSyncedFor.current = null;
            setTranslationHelper(false);
            setKidModeOn(false);
            return;
        }
        setTranslationHelper(!!userProfile.translation_helper);
        setKidModeOn(!!userProfile.kid_mode);
        if (languageSyncedFor.current !== userProfile.id) {
            languageSyncedFor.current = userProfile.id;
            if (isLanguage(userProfile.language) && userProfile.language !== language) {
                setLanguage(userProfile.language);
                return;
            }
        }
        if (userProfile.language !== language) {
            setUserProfile((p) => (p ? {...p, language} : p));
            saveProfileSettings({language}).catch(showFailure());
        }
    }, [token, userProfile, language, setLanguage]);
    // The theme set from the profile (task 18.3) is applied on sign-in if another one is chosen in the browser.
    const presetSyncedFor = useRef<number | null>(null);
    useEffect(() => {
        if (!userProfile || presetSyncedFor.current === userProfile.id) return;
        presetSyncedFor.current = userProfile.id;
        const preset = findPreset(userProfile.theme_preset);
        if (preset && preset.id !== getSavedPresetId()) applyPreset(preset);
    }, [userProfile]);
    // Unlockable appearance (task 18.4): the player's earned achievements; a guest has none.
    useEffect(() => {
        void loadUnlocks(token && userProfile ? userProfile.username : null);
    }, [token, userProfile?.username]); // eslint-disable-line react-hooks/exhaustive-deps -- only a change of the signed-in player reloads the unlocks
    // The "Moderation" item (17.4) is only for a moderator and a player with the unfair play flag (there, an appeal).
    const [showModeration, setShowModeration] = useState(false);
    useEffect(() => {
        if (!token || !userProfile) {
            setShowModeration(false);
            return;
        }
        moderationApi.me().then((m) => setShowModeration(m.is_moderator || m.moderator_needs_two_factor || m.moderator_needs_appointment || m.is_cheater)).catch((err) => {
            quietFailure('moderation menu')(err);   // the entry stays hidden; the failure is logged (task 48.12)
            setShowModeration(false);
        });
    }, [token, userProfile]);

    const [showAuthModal, setShowAuthModal] = useState(false);
    // The return of the Google sign-in (task 23.4): a new player's sign-up token, or the code of a refusal.
    const [googleSignup, setGoogleSignup] = useState<{ token: string; provider: SignInProvider } | null>(null);
    const [authNotice, setAuthNotice] = useState<UiMessage | null>(null);
    // Beta programme (task 24.4): "Report a problem" from any page; whether registration is closed comes from the server.
    const [showReport, setShowReport] = useState(false);
    const siteConfig = useSiteConfig();
    const [serverPing, setServerPing] = useState<number | null>(null);

    const dropdownRef = useRef<HTMLDivElement>(null);
    const navigate = useNavigate();
    const location = useLocation();
    // The board's chunk (task 48.10): needed now on the board's own addresses - the routes render only after the restore
    // of sign-in, and the download runs alongside it - otherwise fetched once the first page is shown and the browser is
    // idle, so going to the board later is instant. A failed fetch is harmless for the same reason as the sign-in
    // window's: opening the board loads it again.
    const [boardFirst] = useState(() => BOARD_PATH.test(location.pathname));
    useEffect(() => {
        if (boardFirst) loadChessboard().catch(quietFailure('board preload'));
    }, [boardFirst]);
    useEffect(() => (boardFirst || !pageShown ? undefined : whenIdle(() => {
        loadChessboard().catch(quietFailure('board preload'));
    })), [boardFirst, pageShown]);
    useDocumentTitle();   // the tab title follows the page and the language (task 48.11)
    // Invitation link (/?invite=CODE): the code is remembered, removed from the address, and a guest gets registration opened at once.
    const [inviteCode] = useState(() => new URLSearchParams(location.search).get('invite')?.trim() || undefined);

    // The check sound is only in learning sections; in games it distracts (owner's decision, 17.11).
    useEffect(() => {
        setCheckSounds(isLearningPath(location.pathname));
    }, [location.pathname]);

    // The board's screen: the fixed board routes and any page showing the main board shell (nav/singleScreen.ts, 48.40).
    const isSingleScreenRoute = useSingleScreen(location.pathname);

    useEffect(() => {
        const unsubscribe = auth.onTokenChange((current) => {
            setToken(current);
            if (!current) {
                setUserProfile(null);
                gameSocket.disconnect();
            }
        });
        // Safety net: if the server does not answer the sign-in restoration, pages do not wait for it longer than three seconds:
        // a guest must see at least what does not need the server.
        const giveUp = setTimeout(() => setSessionChecked(true), SESSION_RESTORE_WAIT_MS);
        void Promise.resolve(auth.restoreSession()).then((restored) => {
            clearTimeout(giveUp);
            setSessionChecked(true);
            if (inviteCode && !restored) setShowAuthModal(true);
        });
        // A page back from a laptop's sleep or an offline spell refreshes a due session at once (task 43.10).
        const stopWakeRefresh = auth.installWakeRefresh();
        return () => {
            clearTimeout(giveUp);
            unsubscribe();
            stopWakeRefresh();
        };
    }, [inviteCode]);

    // A provider's callback (Google, Lichess - task 55.2) returns with ?oauth_signup=<token> (finish the sign-up) or
    // ?oauth_error=<code> (show it in the sign-in window), with ?oauth_provider=<provider> naming it; a link from the
    // settings returns with ?oauth_linked=<provider> (the settings read the identities again). The parameters are removed
    // from the address at once.
    useEffect(() => {
        const query = new URLSearchParams(location.search);
        const signup = query.get(OAUTH_SIGNUP_PARAM);
        const failed = query.get(OAUTH_ERROR_PARAM);
        const linked = query.get(OAUTH_LINKED_PARAM);
        if (!signup && !failed && !linked) return;
        const provider = parseProvider(query.get(OAUTH_PROVIDER_PARAM));
        if (signup) setGoogleSignup({token: signup, provider});
        if (failed) {
            setAuthNotice(serverErrorMessage(failed, {provider: PROVIDER_NAMES[provider]}) ?? uiMessage('common.networkError'));
            setShowAuthModal(true);
        }
        query.delete(OAUTH_SIGNUP_PARAM);
        query.delete(OAUTH_ERROR_PARAM);
        query.delete(OAUTH_PROVIDER_PARAM);
        query.delete(OAUTH_LINKED_PARAM);
        const rest = query.toString();
        navigate(location.pathname + (rest ? `?${rest}` : ''), {replace: true});
    }, [location.pathname, location.search, navigate]);

    // A guest's action that needs an account (services/signInRequest.ts) opens the sign-in window.
    useEffect(() => {
        const open = () => setShowAuthModal(true);
        window.addEventListener(SIGN_IN_REQUEST_EVENT, open);
        return () => window.removeEventListener(SIGN_IN_REQUEST_EVENT, open);
    }, []);

    useEffect(() => {
        if (inviteCode && new URLSearchParams(location.search).has('invite')) {
            navigate(location.pathname, {replace: true});
        }
    }, [inviteCode, location.pathname, location.search, navigate]);

    useEffect(() => {
        if (!token) {
            setUserProfile(null);
            gameSocket.disconnect();
            return;
        }
        // Every signed-in tab holds the one WebSocket from the first page, not only after a visit to the board (task
        // 44.1): the connection is what makes the player "online" for the status dots, and it brings notifications
        // everywhere. A repeated call for the same player (a refreshed token, a profile retry) keeps the open socket.
        gameSocket.connect(token);

        let cancelled = false;
        let retryTimer: ReturnType<typeof setTimeout> | null = null;

        apiResponse(`/profile/me`, {
            headers: {
                'Authorization': `Bearer ${token}`,
                'accept': 'application/json'
            }
        })
            .then(res => {
                if (res.status === 401) {
                    // Only an authorization refusal means the token is invalid (for example, it expired while the
                    // computer slept). A network error or 5xx is no reason to sign out. First refresh the token by
                    // the cookie; if that fails, sign out (the subscription above).
                    void auth.refreshSession();
                    return null;
                }
                if (!res.ok) throw new Error(`profile/me: HTTP ${res.status}`);
                return res.json();
            })
            .then(data => {
                if (!cancelled && data) setUserProfile(data);
            })
            .catch(() => {
                // The profile did not load: we try again, the session is not touched.
                if (!cancelled) retryTimer = setTimeout(() => setProfileRetry(n => n + 1), 3000);
            });

        return () => {
            cancelled = true;
            if (retryTimer) clearTimeout(retryTimer);
        };
    }, [token, profileRetry]);

    useEffect(() => {
        // The ping line is in the profile menu only; a guest's settings menu has none.
        if (!isProfileOpen || !token) return;
        const measurePing = async () => setServerPing(await pingServer());
        measurePing();
        return everyWhileVisible(measurePing, 3000);   // paused in a hidden tab (task 48.18)
    }, [isProfileOpen, token]);

    /** Closes the header menu (the profile menu or a guest's settings menu) and opens a page or the problem report. */
    const go = (path: string) => {
        setIsProfileOpen(false);
        navigate(path);
    };
    const openReport = () => {
        setIsProfileOpen(false);
        setShowReport(true);
    };
    /** An item of a header menu: an icon and a label; testId marks the items the tests open directly. */
    const menuButton = (icon: ReactNode, label: string, onClick: () => void, testId?: string) => (
        <button type="button" onClick={onClick} data-testid={testId}
                className="w-full px-4 py-2 text-left flex items-center gap-3 hover:bg-black/30 transition text-boxwood/90 hover:text-amber-300 cursor-pointer">
            {icon} {label}
        </button>
    );

    const handleLogout = () => {
        void dropPushSubscription();   // this device stops receiving the player's notifications (task 39.63)
        void auth.logout();
        setIsProfileOpen(false);
        navigate('/');
    };

    const handleLogoutEverywhere = async () => {
        // The server revokes all tokens and closes the WebSocket in all tabs and on all devices.
        if (token) {
            try {
                await apiResponse(`/auth/logout-all`, {
                    method: 'POST',
                    headers: {Authorization: `Bearer ${token}`},
                });
            } catch {
                // The network is unavailable: we perform the local sign-out anyway.
            }
        }
        handleLogout();
    };

    useClickOutside(dropdownRef, () => setIsProfileOpen(false));

    const username = userProfile?.username || t('nav.guest');
    // Blitz is the headline rating in the compact navigation (as on chess.com/lichess.org);
    // the full breakdown by bullet/blitz/rapid/classical is on the profile page.
    const userRating = userProfile?.blitz_rating || 1200;
    // A provisional rating (task 17.8) gets a "?" mark while few blitz games have been played.
    const ratingProvisional = Boolean(userProfile?.provisional?.includes('blitz'));
    const ratingLabel = ratingProvisional ? `${userRating}?` : String(userRating);

    // Menu labels and their width thresholds live in components/nav/MainNav.tsx (measured on 17.11 with a wide font: a guest
    // with labels needs up to 1335 px, a signed-in player with all labels up to 1465 px).

    return (
        <BackProvider>
        <div
            className={`w-full flex flex-col text-paper font-sans select-none ${
                isSingleScreenRoute ? 'min-h-dvh xl:h-dvh xl:overflow-hidden' : 'min-h-dvh'
            }`}
        >
            <header
                className="h-14 shrink-0 bg-acacia-dark border-b-2 border-amber-900/60 px-3 sm:px-5 flex items-center justify-between shadow-heavy relative z-30">
                <div className="flex items-center gap-4 2xl:gap-7">
                    {/* The name for a signed-in player appears from 720 px: at 640 px it appeared together with the player's name, and a header
                        with a long name ran out of room (on Windows 8 px, with a wide font more). */}
                    <Link to="/" aria-label="regence" data-testid="logo"
                          className="flex items-center gap-2 cursor-pointer group outline-none transition hover:brightness-110">
                        <LogoEmblem size={50}/>
                        <LogoWordmark
                            className={`hidden ${token && userProfile ? "min-[720px]:inline md:hidden lg:inline" : "min-[440px]:inline"}`}/>
                    </Link>

                    <MainNav signedIn={Boolean(token && userProfile)} kidMode={kidMode}/>
                </div>

                <div className="flex items-center gap-1 sm:gap-3 text-boxwood-light relative" ref={dropdownRef}>
                    <LanguageSwitcher compact/>
                    {token && userProfile && <PlayerSearch/>}
                    {token && userProfile && <NotificationBell/>}
                    {/* A guest's settings menu: settings, "About" and "Report a problem" (29.11: three header icons became one). */}
                    {!(token && userProfile) && (
                        <>
                            <button
                                type="button"
                                onClick={() => setIsProfileOpen(!isProfileOpen)}
                                data-testid="site-menu-open"
                                aria-haspopup="menu"
                                aria-expanded={isProfileOpen}
                                className="p-2 hover:bg-black/30 rounded-md transition text-boxwood/85 hover:text-amber-300 cursor-pointer"
                                title={t('nav.settings')}
                                aria-label={t('nav.settings')}
                            >
                                <SettingsIcon size={19}/>
                            </button>
                            {isProfileOpen && (
                                <div role="menu" aria-label={t('nav.settings')}
                                     className="absolute right-0 top-12 w-64 bg-acacia border-2 border-amber-900/80 rounded-lg shadow-2xl py-1 z-50 text-sm font-medium">
                                    {menuButton(<SettingsIcon size={16} className="text-amber-500"/>, t('nav.settings'), () => go('/settings'))}
                                    {menuButton(<Scale size={16} className="text-amber-500"/>, t('nav.about'), () => go('/about'))}
                                    {menuButton(<Bug size={16} className="text-amber-500"/>, t('nav.reportProblem'), openReport, 'report-problem-menu')}
                                </div>
                            )}
                        </>
                    )}

                    {token && userProfile ? (
                        <>
                            <div
                                onClick={() => setIsProfileOpen(!isProfileOpen)}
                                data-testid="profile-menu-open"
                                className="flex items-center gap-1.5 sm:gap-2.5 border-l border-amber-900/50 cursor-pointer hover:opacity-90 transition select-none py-1 pl-1.5 pr-1 sm:pl-3 sm:pr-2.5 rounded-md hover:bg-black/25"
                            >
                                <PlayerAvatar username={username} avatar={userProfile.avatar}
                                              className="w-8 h-8 rounded border border-amber-900/50 shadow"/>
                                <div className="flex-col items-start hidden sm:flex md:hidden lg:flex">
                                    <span className="font-bold text-xs 2xl:text-sm text-amber-200 leading-tight max-w-[8rem] 2xl:max-w-[10rem] wrap-anywhere"
                                          data-testid="header-username">{username}</span>
                                    <span
                                        className="text-xs text-amber-400 font-mono font-semibold"
                                        title={ratingProvisional ? t('nav.provisional') : undefined}>({ratingLabel})</span>
                                </div>
                                <span className="text-xs text-amber-400 ml-0.5">▼</span>
                            </div>

                            {isProfileOpen && (
                                <div
                                    className="absolute right-0 top-12 w-64 bg-acacia border-2 border-amber-900/80 rounded-lg shadow-2xl py-2 z-50 text-boxwood-light">
                                    <div className="px-4 py-2.5 border-b border-amber-900/40 flex items-center gap-3">
                                        <PlayerAvatar username={username} avatar={userProfile.avatar}
                                                      className="w-10 h-10 rounded border border-amber-900/50 shadow"/>
                                        <div>
                                            <div className="font-bold text-base text-amber-200">{username}</div>
                                            <div
                                                className="text-xs text-amber-400 font-mono">{t('nav.rating', {rating: ratingLabel})}</div>
                                            <div className="text-xs text-emerald-400 flex items-center gap-1.5 mt-0.5">
                                                <span
                                                    className="w-2 h-2 rounded-full bg-emerald-500 inline-block"></span>
                                                {t('nav.online')}
                                            </div>
                                        </div>
                                    </div>

                                    <div className="py-1 border-b border-amber-900/40 text-sm font-medium">
                                        <button
                                            onClick={() => {
                                                setIsProfileOpen(false);
                                                navigate(`/profile/${encodeURIComponent(username)}`);
                                            }}
                                            className="w-full px-4 py-2 text-left flex items-center gap-3 hover:bg-black/30 transition text-boxwood/90 hover:text-amber-300 cursor-pointer"
                                        >
                                            <User size={16} className="text-amber-500"/> {t('nav.profile')}
                                        </button>
                                        {!kidMode && <>
                                        <button
                                            onClick={() => {
                                                setIsProfileOpen(false);
                                                navigate('/messages');
                                            }}
                                            className="w-full px-4 py-2 text-left flex items-center gap-3 hover:bg-black/30 transition text-boxwood/90 hover:text-amber-300 cursor-pointer"
                                        >
                                            <MessageSquare size={16} className="text-amber-500"/> {t('dm.title')}
                                        </button>
                                        </>}
                                        {showModeration && (
                                            <button
                                                onClick={() => {
                                                    setIsProfileOpen(false);
                                                    navigate('/moderation');
                                                }}
                                                className="w-full px-4 py-2 text-left flex items-center gap-3 hover:bg-black/30 transition text-boxwood/90 hover:text-amber-300 cursor-pointer"
                                            >
                                                <Gavel size={16} className="text-amber-500"/> {t('moderation.title')}
                                            </button>
                                        )}
                                        {menuButton(<SettingsIcon size={16} className="text-amber-500"/>, t('nav.settings'), () => go('/settings'))}
                                        {menuButton(<Scale size={16} className="text-amber-500"/>, t('nav.about'), () => go('/about'))}
                                        {menuButton(<Bug size={16} className="text-amber-500"/>, t('nav.reportProblem'), openReport, 'report-problem-menu')}
                                        <button
                                            onClick={handleLogout}
                                            className="w-full px-4 py-2 text-left flex items-center gap-3 hover:bg-red-950/40 transition text-red-300 hover:text-red-200 cursor-pointer"
                                        >
                                            <LogOut size={16} className="text-red-400"/> {t('nav.logout')}
                                        </button>
                                        <button
                                            onClick={handleLogoutEverywhere}
                                            title={t('nav.logoutEverywhereHint')}
                                            className="w-full px-4 py-2 text-left flex items-center gap-3 hover:bg-red-950/40 transition text-red-300/80 hover:text-red-200 cursor-pointer text-sm"
                                        >
                                            <LogOut size={16} className="text-red-500"/> {t('nav.logoutEverywhere')}
                                        </button>
                                    </div>

                                    <div
                                        className="px-4 py-2 text-xs font-mono text-boxwood/70 flex justify-between items-center bg-black/20">
                                        <span>{t('nav.ping', {
                                            value: serverPing === null ? '…'
                                                : serverPing === -1 ? t('nav.pingError') : t('nav.pingMs', {ms: serverPing}),
                                        })}</span>
                                        <span className="text-emerald-400 font-bold">{t('nav.server')}</span>
                                    </div>
                                </div>
                            )}
                        </>
                    ) : (
                        <button
                            onClick={() => setShowAuthModal(true)}
                            aria-label={t('nav.login')}
                            className="flex items-center gap-2 px-2.5 sm:px-4 py-1.5 bg-boxwood text-acacia-dark font-bold text-sm rounded-md hover:bg-boxwood-light transition shadow border border-amber-600/40 cursor-pointer"
                        >
                            {/* On a narrow screen only the icon: otherwise the header is wider than the screen. */}
                            <LogIn size={16}/> <span className="hidden sm:inline">{t('nav.login')}</span>
                        </button>
                    )}
                </div>
            </header>

            {/* The way back from every page that is not a menu entry (owner rule 13.12.2026, nav/backTrail.ts); the board
                screens keep their height for the board. */}
            {/* A live game is one click away from every other page (task 48.24, owner decision 16.12.2026). */}
            {/* The canonical address, hreflang alternates and robots of the page, placed into the head (task 48.25). */}
            <PageHead/>
            {token && userProfile && <ActiveGameBar/>}
            {!isSingleScreenRoute && <BackBar/>}
            {/* The four tournament pages share one tab strip: with people, with bots (task 48.24). */}
            <TournamentTabs signedIn={Boolean(token && userProfile)} kidMode={kidMode}/>

            {/* Below the back bar the page starts close under it (owner request 19.12: no blank strips above lists). */}
            <main
                className={`flex-1 flex justify-center w-full ${
                    isSingleScreenRoute
                        ? 'items-stretch p-2 sm:p-3 xl:py-1.5 xl:overflow-hidden'
                        : 'items-start p-4 sm:p-6 sm:pt-3 overflow-y-auto'
                }`}
            >
                <PageErrorBoundary resetKey={location.pathname}>
                {!sessionChecked ? (
                    // While it is unknown whether the player is signed in: the page place is empty (a fraction of a second), the header is already in place.
                    <div className="flex-1" data-testid="session-restoring" aria-busy="true"/>
                ) : (
                // A page chunk is still downloading: the same quiet empty place as while the session is restored.
                <Suspense fallback={<div className="flex-1" data-testid="page-loading" aria-busy="true"/>}>
                <PageShown onShown={markPageShown}/>
                <Routes>
                    <Route path="/" element={<Chessboard key={boardKey(token)}/>}/>
                    <Route path="/challenge/:inviteCode" element={<Chessboard key={boardKey(token)}/>}/>
                    <Route path="/leaderboard" element={<Leaderboard/>}/>
                    <Route path="/puzzles" element={<PuzzlesPage/>}/>
                    <Route path="/puzzles/books" element={<PuzzleBooksPage/>}/>
                    <Route path="/puzzles/books/:code" element={<PuzzleBookPage/>}/>
                    <Route path="/learn" element={<LearnPage/>}/>
                        <Route path="/learn/course" element={<SupercoursePage/>}/>
                        <Route path="/learn/basics" element={<BasicsPage/>}/>
                        <Route path="/learn/basics/certificate" element={<BasicsCertificatePage/>}/>
                        <Route path="/learn/basics/:sectionId" element={<BasicsSectionPage/>}/>
                        <Route path="/learn/mates" element={<MateCoursePage/>}/>
                        <Route path="/learn/mates/exam" element={<MateExamPage/>}/>
                        <Route path="/learn/mates/:theme" element={<MateConstructionPage/>}/>
                        <Route path="/learn/classics" element={<ClassicsPage/>}/>
                        <Route path="/learn/classics/:gameId" element={<ClassicGamePage/>}/>
                        <Route path="/learn/glossary" element={<GlossaryPage/>}/>
                        <Route path="/learn/endgames" element={<EndgamesPage/>}/>
                        <Route path="/learn/endgames/:exerciseId" element={<EndgameTrainerPage/>}/>
                        <Route path="/tools" element={<ToolsPage/>}/>
                        <Route path="/watch" element={<WatchPage/>}/>
                        <Route path="/arenas" element={<ArenasPage/>}/>
                        <Route path="/correspondence" element={<CorrespondencePage/>}/>
                        <Route path="/support" element={<SupportPage/>}/>
                        <Route path="/correspondence/:id" element={<CorrespondenceBoard token={token}/>}/>
                        <Route path="/simuls" element={<SimulsPage/>}/>
                        <Route path="/simuls/:id" element={<SimulPage/>}/>
                        <Route path="/arenas/:arenaId" element={<ArenaPage/>}/>
                        <Route path="/events" element={<EventsPage/>}/>
                        <Route path="/events/new" element={<EventWizard/>}/>
                        <Route path="/events/:eventId" element={<EventPage/>}/>
                        <Route path="/conferences" element={<ConferencesPage/>}/>
                        <Route path="/teams" element={<TeamsPage/>}/>
                        <Route path="/clubs" element={<ClubsPage/>}/>
                        <Route path="/clubs/join/:code" element={<ClubJoinPage/>}/>
                        <Route path="/clubs/guardian" element={<ClubGuardianPage/>}/>
                        <Route path="/clubs/table-consent" element={<ClubTableConsentPage/>}/>
                        <Route path="/clubs/:id" element={<ClubPage/>}/>
                        <Route path="/study" element={<StudyLobby/>}/>
                        <Route path="/study/:code" element={<StudyRoomPage/>}/>
                        <Route path="/moderation" element={<ModerationPage/>}/>
                        <Route path="/messages" element={<MessagesPage/>}/>
                        <Route path="/messages/:username" element={<MessagesPage/>}/>
                        <Route path="/feed" element={<FeedPage/>}/>
                        <Route path="/friends" element={<FriendsPage/>}/>
                        <Route path="/feed/post/:postId" element={<PostPage/>}/>
                        <Route path="/rules" element={<CommunityRulesPage/>}/>
                        <Route path="/privacy" element={<PrivacyPage/>}/>
                        <Route path="/help" element={<HelpPage/>}/>
                        <Route path="/accessibility" element={<AccessibilityPage/>}/>
                        <Route path="/terms" element={<TermsPage/>}/>
                        {/* Showcase of shared design components: not in the menu (docs/ARCHITECTURE.md#regence-shared-design-components). */}
                        <Route path="/design" element={<DesignGallery/>}/>
                        <Route path="/train" element={<TrainersPage/>}/>
                        <Route path="/train/games" element={<MiniGamesPage/>}/>
                        <Route path="/train/mating" element={<MatingTechniquePage/>}/>
                        <Route path="/train/mating/:classId" element={<MatingTrainerPage/>}/>
                        {/* Chess960 against a bot is played on the main board too (task 48.35): the address opens its New game window there. */}
                        <Route path="/play/960" element={<Navigate to="/" replace state={{chess960: true}}/>}/>
                        {/* A Fischer game against a person is played on the main board (task 48.35): the old address leads there. */}
                        <Route path="/play/960/live" element={<Navigate to="/" replace/>}/>
                        <Route path="/play/960/game/:gameId" element={<Chess960Archive/>}/>
                        <Route path="/workout" element={<WorkoutPage/>}/>
                        <Route path="/exam" element={<ExamPage/>}/>
                        <Route path="/programs" element={<ProgramsPage/>}/>
                        <Route path="/programs/:programId" element={<ProgramPage/>}/>
                        <Route path="/repertoire" element={<RepertoireListPage/>}/>
                        <Route path="/repertoire/:repertoireId" element={<RepertoireEditorPage/>}/>
                        <Route path="/repertoire/:repertoireId/drill" element={<RepertoireDrillPage/>}/>
                        <Route path="/train/games/:gameId" element={<MiniGamePage/>}/>
                        <Route path="/train/games/room/:code" element={<MiniGameRoomPage/>}/>
                        <Route path="/train/:trainerId" element={<TrainerPage/>}/>
                        <Route path="/guess" element={<GuessPage/>}/>
                        <Route path="/guess/:positionId" element={<GuessPage/>}/>
                    <Route path="/learn/:lessonId" element={<LessonPage/>}/>
                    <Route path="/tournaments" element={<TournamentsPage/>}/>
                    <Route path="/tournaments/:tournamentId" element={<TournamentView/>}/>
                    <Route path="/time-machine" element={<TimeMachinePage/>}/>
                    <Route path="/masters" element={<MastersPage/>}/>
                    <Route path="/profile/:targetUsername" element={<Profile/>}/>
                    <Route path="/game/:gameId" element={<SiteGameRoute/>}/>
                    <Route path="/import" element={<ImportPage/>}/>
                    <Route path="/import/game/:gameId" element={<GameViewer key="imported" imported/>}/>
                    <Route path="/import/game/:gameId/960" element={<Chess960Archive key="imported" imported/>}/>
                    <Route path="/library" element={<LibraryPage/>}/>
                    <Route path="/library/game/:gameId" element={<GameViewer key="library" library/>}/>
                    <Route path="/champions" element={<LegendsPage/>}/>
                    <Route path="/champions/:championId" element={<ChampionGames/>}/>
                    <Route path="/about" element={<About/>}/>
                    <Route path="/transparency" element={<TransparencyPage username={username}/>}/>
                    <Route path="/verify-email" element={<VerifyEmailPage/>}/>
                    <Route path="/reset-password" element={<ResetPasswordPage/>}/>
                    <Route path="/guardian-code" element={<GuardianCodePage/>}/>
                    <Route
                        path="/settings"
                        element={
                            <Settings
                                token={token}
                                username={userProfile?.username ?? null}
                                onTokenChange={setToken}
                                onLogoutEverywhere={handleLogoutEverywhere}
                                onAccountDeleted={handleLogout}
                            />
                        }
                    />
                    {/* Any other address: say so and lead home instead of a blank page (visual pass, step 7). */}
                    <Route path="*" element={<NotFoundPage/>}/>
                </Routes>
                </Suspense>
                )}
                </PageErrorBoundary>
            </main>
            {translationHelperOn && <TranslationHelper/>}
            <FailureToasts/>
            <ConfirmHost/>
            {/* Each window loads on demand (task 48.10) under its own Suspense and error boundary (lazyWindow, task 39.69):
                nothing else waits for it, and a failed load is a message with "Try again". */}
            {showReport && <ReportProblem onClose={() => setShowReport(false)}/>}
            {showAuthModal && (
                <AuthModal
                    onSuccess={(newToken) => {
                        setToken(newToken);
                        setShowAuthModal(false);
                        setAuthNotice(null);
                    }}
                    onClose={() => {
                        setShowAuthModal(false);
                        setAuthNotice(null);
                    }}
                    notice={authNotice}
                    googleSignIn={siteConfig.googleSignIn}
                    lichessSignIn={siteConfig.lichessSignIn}
                    turnstileSiteKey={siteConfig.turnstileSiteKey}
                    onFirstGame={(rating) => navigate('/', {state: {firstGame: {rating}}})}
                    onBasics={() => navigate('/learn/basics')}
                    inviteOnly={siteConfig.inviteOnly}
                    inviteCode={inviteCode}
                />
            )}
            <ServerDrainBanner/>
            <MaintenanceBanner/>
            {userProfile?.consent_outdated && userProfile.terms_version && !TERMS_WINDOW_FREE_PATHS.has(location.pathname) && (
                <TermsUpdateModal version={userProfile.terms_version}
                                  onAccepted={() => setUserProfile({...userProfile, consent_outdated: false})}/>
            )}
            {googleSignup && (
                <GoogleSignupModal token={googleSignup.token} provider={googleSignup.provider} inviteOnly={siteConfig.inviteOnly}
                                   onDone={(newToken, next) => {
                                       setToken(newToken);
                                       setGoogleSignup(null);
                                       navigate(next);
                                   }}
                                   onClose={() => setGoogleSignup(null)}/>
            )}
        </div>
        </BackProvider>
    );
}