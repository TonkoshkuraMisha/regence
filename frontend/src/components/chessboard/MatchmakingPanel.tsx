// --- FILE: frontend/src/components/chessboard/MatchmakingPanel.tsx ---
// Opponent search: game type (rated or friendly), a button to challenge in the lobby, and an invitation by link.
// The time control is chosen in TimeControlPicker. Markup only: the lobby challenge and the link are created by the
// useGameSocket hook (WebSocket actions join_queue and create_invite; the link code arrives in the invite_created event).
// The link looks like /challenge/{code}: through it the opponent lands on the main board and accepts the invitation; its
// author can withdraw it (onCancelInvite). In a game by link one can choose the colour, Fischer Random chess or a
// handicap; a handicap game does not change ratings, and Fischer Random chess has no handicap.

import {Loader2, Users, Link2, Check, Copy, X} from 'lucide-react';
import {useI18n} from '../../i18n';
import {challengeLink} from '../../services/social';
import {hasGiver, ODDS} from './odds';
import type {OddsChoice, OddsGiver, OddsKind} from './odds';
import type {ColorPref} from './boardUtils';

export interface MatchmakingPanelProps {
    /** Type of new games: a lobby challenge and an invitation by link. */
    ratedChoice: boolean;
    onRatedChoiceChange: (rated: boolean) => void;
    isSearching: boolean;
    onStartMatchmaking: () => void;
    onCancelMatchmaking: () => void;
    showInvitePanel: boolean;
    onToggleInvitePanel: () => void;
    inviteColorPref: ColorPref;
    onInviteColorPrefChange: (pref: ColorPref) => void;
    /** Handicap in a game by link (21.1); without these props there is no choice. */
    inviteOdds?: OddsChoice;
    onInviteOddsChange?: (odds: OddsChoice) => void;
    /** Variant of a game by link (21.3): ordinary chess or Fischer; without these props there is no choice. */
    inviteVariant?: 'standard' | 'chess960';
    onInviteVariantChange?: (variant: 'standard' | 'chess960') => void;
    /** Code of the created link (invite_created event); null means the link is not created yet or the game type was changed. */
    createdInviteCode: string | null;
    /** The link has just been copied to the clipboard: changes the button label for a couple of seconds. */
    inviteCopied: boolean;
    onCreatePrivateInvite: () => void;
    onCopyInviteLink: () => void;
    /** Withdraws the created link (and a direct challenge made from it); without it there is no withdraw button. */
    onCancelInvite?: () => void;
}

/**
 * Line of a game in progress against a human: "a rated / friendly game is in progress" or the result. The game hall shows it in
 * the left column while the "New game" window is closed.
 */
export function PvpGameStatus({gameOverResult, isRatedGame}: { gameOverResult: string | null; isRatedGame: boolean }) {
    const {t} = useI18n();
    return (
        <div className="text-center py-1.5 px-3 rounded bg-emerald-950/60 border border-emerald-700/50 text-emerald-300 text-xs sm:text-sm font-bold"
             data-testid="pvp-game-status">
            {gameOverResult
                ? t('matchmaking.gameFinished', {result: gameOverResult})
                : t(isRatedGame ? 'matchmaking.ratedInProgress' : 'matchmaking.casualInProgress')}
        </div>
    );
}

/**
 * Opponent search in the lobby (rated or friendly game; pressing again cancels the search) and creating a
 * link to play with a friend. It lives in the "New game" window, which is never shown while a game is running, so the
 * buttons are always there - also after a finished game against a human (task 39.26; leaving that game is the caller's).
 */
export function MatchmakingPanel({
    ratedChoice, onRatedChoiceChange,
    isSearching, onStartMatchmaking, onCancelMatchmaking,
    showInvitePanel, onToggleInvitePanel, inviteColorPref, onInviteColorPrefChange, inviteOdds, onInviteOddsChange,
    inviteVariant = 'standard', onInviteVariantChange, createdInviteCode, inviteCopied, onCreatePrivateInvite, onCopyInviteLink,
    onCancelInvite,
}: MatchmakingPanelProps) {
    const {t} = useI18n();
    return (
        <>
            <div
                role="radiogroup"
                aria-label={t('matchmaking.gameType')}
                className="grid grid-cols-2 gap-1 p-0.5 bg-black/45 rounded border border-amber-900/50"
            >
                {([[true, t('common.rated'), t('matchmaking.ratedHint')],
                    [false, t('common.casual'), t('matchmaking.casualHint')]] as const).map(([rated, label, hint]) => (
                    <button
                        key={String(rated)}
                        type="button"
                        role="radio"
                        aria-checked={ratedChoice === rated}
                        title={hint}
                        disabled={isSearching}
                        onClick={() => onRatedChoiceChange(rated)}
                        className={`py-1 px-2 rounded text-xs font-bold transition cursor-pointer disabled:cursor-not-allowed disabled:opacity-60 ${
                            ratedChoice === rated ? 'bg-amber-700 text-white' : 'text-boxwood/70 hover:text-amber-200'
                        }`}
                    >
                        {label}
                    </button>
                ))}
            </div>

            <div className="grid grid-cols-[1fr_auto] gap-2">
                <button
                    onClick={isSearching ? onCancelMatchmaking : onStartMatchmaking}
                    className={`flex items-center justify-center gap-2 px-3 py-1.5 font-bold text-xs sm:text-sm rounded-md transition shadow border cursor-pointer ${
                        isSearching
                            ? 'bg-red-900/85 text-red-100 border-red-700 hover:bg-red-900'
                            : 'bg-boxwood text-acacia-dark border-amber-700/50 hover:bg-boxwood-light'
                    }`}
                >
                    {isSearching ? <Loader2 className="animate-spin" size={15}/> : <Users size={15}/>}
                    {t(isSearching ? 'matchmaking.cancelSearch' : 'matchmaking.findOpponent')}
                </button>

                <button
                    type="button"
                    onClick={onToggleInvitePanel}
                    className={`px-2.5 py-1.5 rounded-md border text-xs font-bold flex items-center gap-1.5 transition cursor-pointer shadow ${
                        showInvitePanel
                            ? 'bg-amber-700 text-white border-amber-400'
                            : 'bg-black/45 hover:bg-black/65 text-amber-200 border-amber-700/50'
                    }`}
                    title={t('matchmaking.withFriendHint')}
                >
                    <Link2 size={14}/> {t('matchmaking.withFriend')}
                </button>
            </div>

            {showInvitePanel && (
                <div className="p-2 rounded bg-black/45 border border-amber-700/40 flex flex-col gap-1.5">
                    <div className="flex items-center justify-between text-xs font-bold text-amber-200">
                        <span>{t('matchmaking.friendColor')}</span>
                        <div className="flex items-center gap-1 bg-black/50 p-0.5 rounded border border-amber-900/50">
                            {(['white', 'random', 'black'] as const).map(c => (
                                <button
                                    key={c}
                                    type="button"
                                    onClick={() => onInviteColorPrefChange(c)}
                                    className={`px-2 py-0.5 rounded text-xs font-bold transition cursor-pointer ${
                                        inviteColorPref === c ? 'bg-amber-700 text-white' : 'text-boxwood/70 hover:text-amber-200'
                                    }`}
                                >
                                    {t(c === 'white' ? 'matchmaking.colorWhite' : c === 'black' ? 'matchmaking.colorBlack' : 'matchmaking.colorRandom')}
                                </button>
                            ))}
                        </div>
                    </div>

                    {onInviteVariantChange && !createdInviteCode && (
                        <label className="flex flex-wrap items-center gap-1.5 text-xs text-amber-200" data-testid="invite-variant">
                            {t('matchmaking.variant')}
                            <select value={inviteVariant} data-testid="invite-variant-select"
                                    onChange={(e) => onInviteVariantChange(e.target.value as 'standard' | 'chess960')}
                                    className="bg-black/40 rounded px-1 py-0.5">
                                <option value="standard">{t('matchmaking.variants.standard')}</option>
                                <option value="chess960">{t('matchmaking.variants.chess960')}</option>
                            </select>
                            {inviteVariant === 'chess960' && <span className="w-full text-boxwood/70">{t('matchmaking.variants.chess960Note')}</span>}
                        </label>
                    )}

                    {inviteOdds && onInviteOddsChange && !createdInviteCode && inviteVariant !== 'chess960' && (
                        <div className="flex flex-wrap items-center gap-1.5 text-xs text-amber-200" data-testid="invite-odds">
                            <label className="flex items-center gap-1.5 min-w-0">
                                {t('odds.label')}
                                <select value={inviteOdds.kind} data-testid="invite-odds-kind"
                                        onChange={(e) => onInviteOddsChange({...inviteOdds, kind: e.target.value as OddsKind})}
                                        className="bg-black/40 rounded px-1 py-0.5 min-w-0 max-w-[11rem]">
                                    {ODDS.map((kind) => <option key={kind} value={kind}>{t(`odds.kinds.${kind}`)}</option>)}
                                </select>
                            </label>
                            {hasGiver(inviteOdds.kind) && (
                                <select value={inviteOdds.giver} aria-label={t('odds.giver')} data-testid="invite-odds-giver"
                                        onChange={(e) => onInviteOddsChange({...inviteOdds, giver: e.target.value as OddsGiver})}
                                        className="bg-black/40 rounded px-1 py-0.5">
                                    <option value="me">{t('odds.iGive')}</option>
                                    <option value="opponent">{t('odds.opponentGives')}</option>
                                </select>
                            )}
                            {inviteOdds.kind !== 'none' && <span className="w-full text-boxwood/70">{t('odds.unrated')}</span>}
                        </div>
                    )}

                    {!createdInviteCode ? (
                        <button
                            type="button"
                            onClick={onCreatePrivateInvite}
                            className="w-full py-1.5 px-3 rounded bg-amber-800/70 hover:bg-amber-700 text-amber-100 text-xs font-bold flex items-center justify-center gap-1.5 transition cursor-pointer shadow"
                        >
                            <Link2 size={13}/> {t('matchmaking.createLink')}
                        </button>
                    ) : (
                        <div className="flex items-center gap-1.5">
                            <input
                                type="text"
                                readOnly
                                value={challengeLink(createdInviteCode, window.location.origin)}
                                className="flex-1 bg-black/60 border border-amber-700/50 rounded px-2 py-1 text-xs font-mono text-amber-200 outline-none"
                            />
                            <button
                                type="button"
                                onClick={onCopyInviteLink}
                                className="px-2.5 py-1 rounded bg-emerald-800 hover:bg-emerald-700 text-emerald-100 text-xs font-bold flex items-center gap-1 shrink-0 cursor-pointer"
                            >
                                {inviteCopied ? <Check size={13}/> : <Copy size={13}/>}
                                {t(inviteCopied ? 'matchmaking.copied' : 'matchmaking.copy')}
                            </button>
                            {onCancelInvite && (
                                <button
                                    type="button"
                                    onClick={onCancelInvite}
                                    data-testid="invite-cancel"
                                    title={t('matchmaking.cancelLinkHint')}
                                    className="px-2.5 py-1 rounded bg-red-900/85 hover:bg-red-900 text-red-100 text-xs font-bold flex items-center gap-1 shrink-0 cursor-pointer"
                                >
                                    <X size={13}/> {t('matchmaking.cancelLink')}
                                </button>
                            )}
                        </div>
                    )}
                </div>
            )}
        </>
    );
}
