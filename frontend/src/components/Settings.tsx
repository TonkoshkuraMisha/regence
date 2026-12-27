// --- FILE: frontend/src/components/Settings.tsx ---
// Settings: appearance (site colours - settings/SiteSkinSection.tsx, theme sets, board, pieces, page background, move notation - task 36.9, sound), avatar, language, the "translation
// helper" mode, e-mail for password reset, password change with ending sessions on other devices, kid mode
// (settings/KidModeSection.tsx), export and deletion of one's own data (deletion closes the account at once and erases it
// after a grace period; a child's account may confirm it with the guardian code instead of the password, task 39.88). Appearance is stored in localStorage (config/siteSkin.ts, boardAppearance.ts, pageBackground.ts, boardPrefs.ts);
// the avatar, theme set and translation mode are in the profile on the server (services/profileSettings.ts, GET /profile/me);
// password, e-mail and deletion are /auth/change-password and /account/*. Route is App.tsx. Every form that takes the
// account password carries the account's name for the password manager (settings/AccountNameField.tsx, task 41.21).

import {useEffect, useState} from 'react';
import {Link} from 'react-router-dom';
import {ArrowLeft, AtSign, Check, Download, KeyRound, Languages, Lock, LogOut, Palette, Settings as SettingsIcon, Trash2, Volume2, VolumeX} from 'lucide-react';
import {accountApi} from '../services/account';
import {
    BOARD_THEMES,
    PIECE_SETS,
    getPieceSvgUrl,
    hasAnalysisAppearance,
    getAnalysisBoardThemeKey,
    setAnalysisAppearance,
    boardThemeOf,
} from '../config/boardAppearance';
import {errorMessage} from '../services/apiErrors';
import {PAGE_PALETTES, PAGE_PATTERNS, applyPageBackground, getSavedPagePalette, getSavedPagePattern, pageBackgroundStyle} from '../config/pageBackground';
import type {PagePalette, PagePattern} from '../config/pageBackground';
import {THEME_PRESETS, applyPreset} from '../config/themePresets';
import type {ThemePreset} from '../config/themePresets';
import {ThemePreview} from './settings/ThemePreview';
import {AvatarPicker} from './AvatarPicker';
import {unlockText, useUnlocks} from '../config/unlocks';
import {SOUND_SETS} from '../services/soundEngine';
import {setBoardPref, useBoardPrefs} from '../config/boardPrefs';
import type {BoardPrefs} from '../config/boardPrefs';
import type {SoundSetId} from '../services/soundEngine';
import {gameSocket, withSessionsRevoked} from '../services/gameSocket';
import {useBoardLook} from '../hooks/useBoardLook';
import {useSoundToggle} from '../hooks/useSoundToggle';
import {soundEngine} from '../services/soundEngine';
import {gameStartAlertEnabled, setGameStartAlert} from '../services/gameStartAlert';
import {useI18n} from '../i18n';
import {MIN_PASSWORD_LENGTH} from '../config/passwordRules';
import {renderUiMessage} from '../i18n';
import type {UiMessage} from '../i18n';
import LanguageSwitcher from './LanguageSwitcher';
import {InstallAppSection} from './settings/InstallAppSection';
import {NotationSection} from './settings/NotationSection';
import {SiteSkinSection} from './settings/SiteSkinSection';
import {PushSection} from './settings/PushSection';
import {SignInMethodsSection} from './settings/SignInMethodsSection';
import {DevicesSection} from './settings/DevicesSection';
import {TwoStepSection} from './settings/TwoStepSection';
import {InviteFriend} from './InviteFriend';
import {KidModeSection} from './settings/KidModeSection';
import {AccountNameField} from './settings/AccountNameField';
import {downloadMyGamesPgn} from '../services/transparency';
import {saveProfileSettings, setTranslationHelper} from '../services/profileSettings';
import {clearToken, setToken} from '../services/authToken';
import {showFailure} from '../services/failures';
import {confirmAction} from '../services/confirm';
import {buttonClasses} from './ui/Button';


/** token and username are empty for a guest: then only local appearance is available. */
interface SettingsProps {
    token: string | null;
    username: string | null;
    /** The server issued a new token (after a password change the previous ones are revoked). */
    onTokenChange: (token: string) => void;
    onLogoutEverywhere: () => void | Promise<void>;
    /** Account deleted (task 17.5): the token is already invalid, so sign out. */
    onAccountDeleted?: () => void;
}

// Shared styling classes of sections, headings, fields and choice options.
const sectionClass = 'bg-acacia-dark border border-amber-900/40 p-5 rounded shadow-heavy';
const headingClass = 'text-lg font-bold text-amber-200 mb-3 flex items-center gap-2';
const inputClass =
    'field w-full px-3 py-2';
// The name of a board, piece set or page background in a picker cell: it wraps onto a second line in a narrow cell
// (a phone shows two cells a row) instead of being cut with an ellipsis, so every option can be read.
const OPTION_LABEL = 'min-w-0 leading-tight break-words';
const optionClass = (active: boolean) =>
    `p-2 rounded-md border text-left text-sm transition cursor-pointer flex items-center gap-2.5 ${
        active
            ? 'bg-amber-800/70 border-amber-400 text-white'
            : 'bg-black/35 border-amber-900/40 text-boxwood/85 hover:border-amber-600/60'
    }`;

/** Settings page; server sections are shown only when signed in. */
export default function Settings({token, username, onTokenChange, onLogoutEverywhere, onAccountDeleted}: SettingsProps) {
    const {t, language} = useI18n();
    const boardLook = useBoardLook();
    const boardThemeKey = boardLook.themeKey;
    // Page background (task 18.1): a pattern and a palette.
    const [pagePattern, setPagePattern] = useState<PagePattern>(() => getSavedPagePattern());
    const [pagePalette, setPagePalette] = useState<PagePalette>(() => getSavedPagePalette());
    const selectPageBackground = (pattern: PagePattern, palette: PagePalette) => {
        setPagePattern(pattern);
        setPagePalette(palette);
        applyPageBackground(pattern, palette, true);
    };
    const pieceSetKey = boardLook.pieceSetKey;
    // A separate theme for game review (task 18.3): a set (board and pieces) or "as in the game".
    const [analysisPreset, setAnalysisPreset] = useState<string>(() => (hasAnalysisAppearance()
        ? THEME_PRESETS.find((p) => p.board === getAnalysisBoardThemeKey())?.id ?? 'custom' : 'same'));
    const chooseAnalysisPreset = (id: string) => {
        setAnalysisPreset(id);
        const preset = THEME_PRESETS.find((p) => p.id === id);
        setAnalysisAppearance(preset?.board ?? null, preset?.pieces ?? null);
    };
    const {muted: isMuted, toggle: toggleSound} = useSoundToggle();
    // "Your game has started" in a hidden tab (44.15): on by default, kept in this browser.
    const [startAlert, setStartAlertState] = useState(gameStartAlertEnabled);
    const toggleStartAlert = () => {
        setGameStartAlert(!startAlert);
        setStartAlertState(!startAlert);
    };
    // Board settings (task 18.4).
    const boardPrefs = useBoardPrefs();
    // Unlockable appearance (task 18.4): a locked one is shown with a lock and a condition, it cannot be chosen.
    const lockOf = useUnlocks();
    const presetLock = (preset: ThemePreset) => lockOf('board', preset.board) ?? lockOf('pieces', preset.pieces);
    // Theme sets (task 18.3): a set is "selected" while all its parts match the current settings.
    const [soundSet, setSoundSetState] = useState<SoundSetId>(() => soundEngine.getSoundSet());
    const activePreset = THEME_PRESETS.find((p) => p.board === boardThemeKey && p.pieces === pieceSetKey
        && p.pattern === pagePattern && p.palette === pagePalette && p.sound === soundSet);
    const choosePreset = (preset: ThemePreset) => {
        applyPreset(preset);
        boardLook.chooseTheme(preset.board);
        boardLook.choosePieceSet(preset.pieces);
        setPagePattern(preset.pattern);
        setPagePalette(preset.palette);
        setSoundSetState(preset.sound);
        if (token) saveProfileSettings({theme_preset: preset.id}).catch(showFailure());
    };
    const chooseSoundSet = (id: SoundSetId) => {
        soundEngine.setSoundSet(id);
        setSoundSetState(id);
        soundEngine.play('move');
    };

    const [currentPassword, setCurrentPassword] = useState('');
    const [newPassword, setNewPassword] = useState('');
    const [repeatPassword, setRepeatPassword] = useState('');
    const [passwordError, setPasswordError] = useState<UiMessage | null>(null);
    const [passwordSaved, setPasswordSaved] = useState(false);
    const [isSaving, setIsSaving] = useState(false);
    // My data (tasks 17.5, 23.1): export and deletion of the account.
    const [dataError, setDataError] = useState<UiMessage | null>(null);
    const [deletePassword, setDeletePassword] = useState('');
    const [isDeleting, setIsDeleting] = useState(false);
    // A child's account may be deleted with the guardian code instead of the password (task 39.88).
    const [deleteByGuardian, setDeleteByGuardian] = useState(false);
    // E-mail (task 17.5): optional, needed for password reset; linked by a link from an email.
    const [email, setEmail] = useState<string | null>(null);
    const [emailInput, setEmailInput] = useState('');
    const [emailPassword, setEmailPassword] = useState('');
    const [emailNotice, setEmailNotice] = useState<UiMessage | null>(null);
    const [emailError, setEmailError] = useState<UiMessage | null>(null);
    // The "translation helper" mode (task 17.7) is stored in the profile.
    const [helper, setHelper] = useState(false);
    // Avatar from the own set (task 18.4) is stored in the profile.
    const [avatar, setAvatar] = useState<string | null>(null);
    // Whether others see my status dot (task 44.1) is stored in the profile.
    const [showPresence, setShowPresence] = useState(true);
    // Kid mode (task 23.1) and whether turning it off needs the guardian code.
    const [kidMode, setKidMode] = useState(false);
    const [guardianCodeSet, setGuardianCodeSet] = useState(false);

    useEffect(() => {
        if (!token) return;
        void (async () => {
            try {
                const me = await accountApi.me();
                setEmail(me?.email ?? null);
                setHelper(!!me?.translation_helper);
                setAvatar(me?.avatar ?? null);
                setShowPresence(me?.show_presence ?? true);
                setKidMode(!!me?.kid_mode);
                setGuardianCodeSet(!!me?.kid_guardian_code);
            } catch {
                // The address could not be learned: the section will show "not linked", one can still link it.
            }
        })();
    }, [token]);

    /** Linking or unlinking the e-mail: a request, then onOk; a refusal is a message under the field. */
    const emailRequest = async (request: () => Promise<unknown>, onOk: () => void) => {
        if (!token) return;
        setEmailError(null);
        setEmailNotice(null);
        try {
            await request();
            setEmailPassword('');
            onOk();
        } catch (err) {
            setEmailError(errorMessage(err, 'settings.emailFailed'));
        }
    };

    // A child's account (a guardian code is set): the address is the guardian's, so the server asks for the guardian
    // code instead of the password (task 39.2); the one field carries whichever is needed.
    const emailSecret = () => (guardianCodeSet ? {guardian_code: emailPassword} : {password: emailPassword});

    const sendEmailLink = (e: React.FormEvent) => {
        e.preventDefault();
        const address = emailInput.trim();
        void emailRequest(() => accountApi.linkEmail(address, emailSecret(), language),
            () => setEmailNotice({key: 'settings.emailSent', params: {email: address}}));
    };

    const removeEmail = () => {
        void emailRequest(() => accountApi.removeEmail(emailSecret()), () => {
            setEmail(null);
            setEmailNotice({key: 'settings.emailRemoved'});
        });
    };

    const downloadMyData = async () => {
        if (!token) return;
        setDataError(null);
        try {
            const blob = new Blob([JSON.stringify(await accountApi.exportData(), null, 2)], {type: 'application/json'});
            const url = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = `regence-${username ?? 'data'}.json`;
            link.click();
            URL.revokeObjectURL(url);
        } catch (err) {
            setDataError(errorMessage(err, 'settings.exportFailed'));
        }
    };

    const deleteAccount = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!token || !deletePassword || !(await confirmAction(t('settings.deleteConfirm')))) return;
        setDataError(null);
        setIsDeleting(true);
        try {
            const byGuardian = guardianCodeSet && deleteByGuardian;
            await accountApi.deleteAccount(byGuardian ? {guardian_code: deletePassword} : {password: deletePassword});
            gameSocket.disconnect();
            clearToken();
            onAccountDeleted?.();
        } catch (err) {
            setDataError(errorMessage(err, 'settings.deleteFailed'));
        } finally {
            setIsDeleting(false);
        }
    };

    const selectBoardTheme = boardLook.chooseTheme;

    const selectPieceSet = (setId: string) => {
        boardLook.choosePieceSet(setId);
        soundEngine.play('move');
    };

    const handleChangePassword = async (e: React.FormEvent) => {
        e.preventDefault();
        setPasswordSaved(false);
        if (newPassword.length < MIN_PASSWORD_LENGTH) {
            setPasswordError({key: 'settings.passwordTooShort', params: {min: MIN_PASSWORD_LENGTH}});
            return;
        }
        if (newPassword !== repeatPassword) {
            setPasswordError({key: 'settings.passwordsDiffer'});
            return;
        }
        if (!token) return;

        setPasswordError(null);
        setIsSaving(true);
        try {
            // A password change revokes all tokens; the socket is closed first and restored if it fails
            // (withSessionsRevoked). New refresh cookie: the previous sessions are revoked (task 17.5).
            const accessToken = await withSessionsRevoked(() => accountApi.changePassword(currentPassword, newPassword), token);
            setToken(accessToken);
            onTokenChange(accessToken);
            setCurrentPassword('');
            setNewPassword('');
            setRepeatPassword('');
            setPasswordSaved(true);
        } catch (err) {
            setPasswordError(errorMessage(err, 'settings.passwordChangeFailed'));
        } finally {
            setIsSaving(false);
        }
    };

    return (
        <div className="w-full max-w-4xl flex flex-col gap-5 text-boxwood-light">
            <div className={`${sectionClass} flex items-center justify-between gap-4`}>
                <div className="flex items-center gap-4">
                    <div
                        className="w-12 h-12 rounded-lg bg-black/40 border-2 border-amber-600/50 flex items-center justify-center text-amber-400 shrink-0">
                        <SettingsIcon size={26}/>
                    </div>
                    <div>
                        <h1 className="text-2xl font-bold text-amber-200">{t('settings.title')}</h1>
                        <p className="text-sm text-boxwood/75">
                            {username ? t('settings.account', {username}) : t('settings.guestNote')}
                        </p>
                    </div>
                </div>
                <Link to="/" className="text-amber-400 hover:underline flex items-center gap-1.5 text-sm shrink-0">
                    <ArrowLeft size={15}/> {t('common.backToGame')}
                </Link>
            </div>

            {token && username && (
                <section className={sectionClass}>
                    <h2 className={headingClass}><Palette size={18} className="text-amber-400"/> {t('settings.avatar')}</h2>
                    <AvatarPicker username={username} value={avatar} onChange={(code) => {
                        const previous = avatar;
                        setAvatar(code);
                        saveProfileSettings({avatar: code}).catch((err: unknown) => {
                            setAvatar(previous);
                            showFailure()(err);
                        });
                    }}/>
                    <label className="flex items-start gap-2 text-sm mt-1 cursor-pointer">
                        <input type="checkbox" checked={showPresence} data-testid="show-presence-toggle" className="mt-1"
                               onChange={(e) => {
                                   const value = e.target.checked;
                                   setShowPresence(value);
                                   // A refusal puts the switch back: it must never say "hidden" while the dot is shown.
                                   saveProfileSettings({show_presence: value}).catch((err: unknown) => {
                                       setShowPresence(!value);
                                       showFailure()(err);
                                   });
                               }}/>
                        <span>
                            <span className="font-bold">{t('presence.settingTitle')}</span>
                            <span className="block text-xs text-boxwood/70">{t('presence.settingHint')}</span>
                        </span>
                    </label>
                </section>
            )}

            <SiteSkinSection sectionClass={sectionClass} headingClass={headingClass} optionClass={optionClass}/>

            <section className={sectionClass} data-testid="theme-presets">
                <h2 className={headingClass}><Palette size={18} className="text-amber-400"/> {t('settings.presets')}</h2>
                <p className="text-sm text-boxwood/75 mb-3">{t('settings.presetsHint')}</p>
                <div className="grid grid-cols-2 lg:grid-cols-3 gap-2 sm:gap-3">
                    {THEME_PRESETS.map((preset) => {
                        const lock = presetLock(preset);
                        return (
                        <button
                            key={preset.id}
                            type="button"
                            aria-pressed={activePreset?.id === preset.id}
                            data-testid={`preset-${preset.id}`}
                            disabled={Boolean(lock)}
                            title={lock ? unlockText(lock) : undefined}
                            onClick={() => choosePreset(preset)}
                            className={`${optionClass(activePreset?.id === preset.id)} flex-col items-stretch disabled:opacity-60 disabled:cursor-not-allowed`}
                        >
                            <ThemePreview preset={preset}/>
                            <span className="font-bold flex items-center gap-1">{lock && <Lock size={12} className="text-amber-400 shrink-0" aria-label={unlockText(lock)}/>}{t(`settings.presetNames.${preset.id}.name`)}</span>
                            {lock && <span className="text-xs text-amber-300" data-testid={`lock-preset-${preset.id}`}>{unlockText(lock)}</span>}
                            <span className="text-xs text-boxwood/70">{t(`settings.presetNames.${preset.id}.description`)}</span>
                        </button>
                        );
                    })}
                </div>
            </section>

            <section className={sectionClass}>
                <h2 className={headingClass}><Palette size={18} className="text-amber-400"/> {t('settings.boardAndPieces')}</h2>

                <div className="text-xs text-boxwood/65 font-bold mb-1.5">{t('settings.board')}</div>
                <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 mb-4">
                    {Object.values(BOARD_THEMES).map((theme) => {
                        const lock = lockOf('board', theme.id);
                        return (
                        <button
                            key={theme.id}
                            type="button"
                            aria-pressed={boardThemeKey === theme.id}
                            data-testid={`board-${theme.id}`}
                            disabled={Boolean(lock) && boardThemeKey !== theme.id}
                            title={lock ? unlockText(lock) : undefined}
                            onClick={() => selectBoardTheme(theme.id)}
                            className={`${optionClass(boardThemeKey === theme.id)} disabled:opacity-55 disabled:cursor-not-allowed`}
                        >
                            <span className="grid grid-cols-2 w-7 h-7 rounded overflow-hidden border border-black/50 shrink-0">
                                <span style={{backgroundColor: theme.light}}/>
                                <span style={{backgroundColor: theme.dark}}/>
                                <span style={{backgroundColor: theme.dark}}/>
                                <span style={{backgroundColor: theme.light}}/>
                            </span>
                            <span className={OPTION_LABEL}>{theme.name}</span>
                            {lock && <Lock size={12} className="text-amber-400 shrink-0" aria-label={unlockText(lock)}/>}
                        </button>
                        );
                    })}
                </div>

                <div className="text-xs text-boxwood/65 font-bold mb-1.5">{t('settings.pieces')}</div>
                {/* One set a row on a phone: a set name carries its style in brackets ("Lewis (Medieval)"), and in half a
                    phone width the bracketed word would break in the middle. */}
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    {Object.values(PIECE_SETS).map((set) => {
                        const lock = lockOf('pieces', set.id);
                        return (
                        <button
                            key={set.id}
                            type="button"
                            aria-pressed={pieceSetKey === set.id}
                            data-testid={`pieces-${set.id}`}
                            title={lock ? unlockText(lock) : set.description}
                            disabled={Boolean(lock) && pieceSetKey !== set.id}
                            onClick={() => selectPieceSet(set.id)}
                            className={`${optionClass(pieceSetKey === set.id)} disabled:opacity-55 disabled:cursor-not-allowed`}
                        >
                            <span
                                className="w-9 h-9 rounded shrink-0 flex items-center justify-center"
                                style={{backgroundColor: boardThemeOf(boardThemeKey).dark}}
                            >
                                <img loading="lazy" decoding="async" src={getPieceSvgUrl(set.id, 'w', 'n')} alt="" className="w-8 h-8" draggable={false}/>
                            </span>
                            <span className={OPTION_LABEL}>{set.name}</span>
                            {lock && <Lock size={12} className="text-amber-400 shrink-0" aria-label={unlockText(lock)}/>}
                        </button>
                        );
                    })}
                </div>

                <label className="flex flex-wrap items-center gap-2 text-sm mt-4">
                    <span className="text-xs text-boxwood/65 font-bold">{t('settings.analysisTheme')}</span>
                    <select value={analysisPreset} onChange={(e) => chooseAnalysisPreset(e.target.value)} data-testid="analysis-theme"
                            className="field px-2 py-1">
                        <option value="same">{t('settings.analysisSame')}</option>
                        {analysisPreset === 'custom' && <option value="custom">{t('settings.analysisCustom')}</option>}
                        {THEME_PRESETS.map((preset) => (
                            <option key={preset.id} value={preset.id} disabled={Boolean(presetLock(preset))}>
                                {t(`settings.presetNames.${preset.id}.name`)}
                            </option>
                        ))}
                    </select>
                </label>

                <div className="text-xs text-boxwood/65 font-bold mb-1.5 mt-4">{t('settings.pageBackground')}</div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mb-2" data-testid="page-patterns">
                    {PAGE_PATTERNS.map((pattern) => (
                        <button
                            key={pattern}
                            type="button"
                            aria-pressed={pagePattern === pattern}
                            onClick={() => selectPageBackground(pattern, pagePalette)}
                            className={optionClass(pagePattern === pattern)}
                        >
                            <span className="w-9 h-9 rounded shrink-0 border border-black/50" style={pageBackgroundStyle(pattern, pagePalette)}/>
                            <span className={OPTION_LABEL}>{t(`settings.pagePatterns.${pattern}`)}</span>
                        </button>
                    ))}
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2" data-testid="page-palettes">
                    {(Object.keys(PAGE_PALETTES) as PagePalette[]).map((palette) => (
                        <button
                            key={palette}
                            type="button"
                            aria-pressed={pagePalette === palette}
                            onClick={() => selectPageBackground(pagePattern, palette)}
                            className={optionClass(pagePalette === palette)}
                        >
                            <span className="w-5 h-5 rounded-full shrink-0 border border-black/50" style={{backgroundColor: PAGE_PALETTES[palette]}}/>
                            <span className={OPTION_LABEL}>{t(`settings.pagePalettes.${palette}`)}</span>
                        </button>
                    ))}
                </div>
            </section>

            <section className={sectionClass} data-testid="board-prefs">
                <h2 className={headingClass}><SettingsIcon size={18} className="text-amber-400"/> {t('settings.boardPrefs.title')}</h2>
                <div className="flex flex-col gap-3 text-sm">
                    {([
                        ['lastMove', ['highlight', 'arrow', 'both']],
                        ['moveInput', ['both', 'click']],
                        ['captured', ['value', 'kind', 'order']],
                    ] as const).map(([key, values]) => (
                        <div key={key} className="flex flex-col gap-1">
                            <span className="text-xs text-boxwood/65 font-bold">{t(`settings.boardPrefs.${key}.label`)}</span>
                            <div className="flex flex-wrap gap-2" role="radiogroup" aria-label={t(`settings.boardPrefs.${key}.label`)}>
                                {values.map((value) => (
                                    <button key={value} type="button" role="radio" aria-checked={boardPrefs[key] === value}
                                            data-testid={`pref-${key}-${value}`}
                                            onClick={() => setBoardPref(key, value as BoardPrefs[typeof key])}
                                            className={optionClass(boardPrefs[key] === value)}>
                                        {t(`settings.boardPrefs.${key}.${value}` as never)}
                                    </button>
                                ))}
                            </div>
                        </div>
                    ))}
                    {(['quickMove', 'animateOpponent'] as const).map((key) => (
                        <label key={key} className="flex items-start gap-2 cursor-pointer">
                            <input type="checkbox" checked={boardPrefs[key]} data-testid={`pref-${key}`} className="mt-1"
                                   onChange={(e) => setBoardPref(key, e.target.checked)}/>
                            <span>
                                <span className="font-bold">{t(`settings.boardPrefs.${key}.label`)}</span>
                                <span className="block text-xs text-boxwood/70">{t(`settings.boardPrefs.${key}.hint`)}</span>
                            </span>
                        </label>
                    ))}
                </div>
            </section>

            <section className={sectionClass}>
                <h2 className={headingClass}><Languages size={18} className="text-amber-400"/> {t('settings.language')}</h2>
                <LanguageSwitcher/>
                {token && (
                    <label className="flex items-start gap-2 text-sm mt-1 cursor-pointer">
                        <input type="checkbox" checked={helper} data-testid="translation-helper-toggle" className="mt-1"
                               onChange={(e) => {
                                   const value = e.target.checked;
                                   setHelper(value);
                                   setTranslationHelper(value);
                                   saveProfileSettings({translation_helper: value}).catch((err: unknown) => {
                                       setHelper(!value);
                                       setTranslationHelper(!value);
                                       showFailure()(err);
                                   });
                               }}/>
                        <span>
                            <span className="font-bold">{t('translationHelper.setting')}</span>
                            <span className="block text-xs text-boxwood/70">{t('translationHelper.settingHint')}</span>
                        </span>
                    </label>
                )}
            </section>

            <InstallAppSection sectionClass={sectionClass} headingClass={headingClass}/>
            <PushSection sectionClass={sectionClass} headingClass={headingClass}/>
            <SignInMethodsSection sectionClass={sectionClass} headingClass={headingClass} inputClass={inputClass}
                                  guardianCodeSet={guardianCodeSet} username={username}/>
            {token && <TwoStepSection sectionClass={sectionClass} headingClass={headingClass} onTokenChange={onTokenChange}
                                      username={username}/>}
            {token && <DevicesSection sectionClass={sectionClass} headingClass={headingClass}/>}
            <InviteFriend/>

            <NotationSection sectionClass={sectionClass} headingClass={headingClass} optionClass={optionClass}/>

            <section className={sectionClass}>
                <h2 className={headingClass}>
                    {isMuted ? <VolumeX size={18} className="text-amber-400"/> : <Volume2 size={18} className="text-amber-400"/>}
                    {t('settings.sound')}
                </h2>
                <div className="flex flex-wrap items-center gap-3">
                    <button
                        type="button"
                        role="switch"
                        aria-checked={!isMuted}
                        onClick={toggleSound}
                        className={`px-4 py-2 rounded-md border text-sm font-bold transition cursor-pointer ${
                            isMuted
                                ? 'bg-black/40 border-amber-900/60 text-boxwood/80 hover:border-amber-600/60'
                                : 'bg-emerald-900/60 border-emerald-600/70 text-emerald-100 hover:bg-emerald-900/80'
                        }`}
                    >
                        {t(isMuted ? 'settings.soundOff' : 'settings.soundOn')}
                    </button>
                    <button
                        type="button"
                        disabled={isMuted}
                        onClick={() => soundEngine.play('capture')}
                        className={buttonClasses('secondary', 'md')}
                    >
                        {t('settings.soundTest')}
                    </button>
                </div>
                <div className="flex flex-wrap gap-2 mt-3" data-testid="sound-sets">
                    {(Object.keys(SOUND_SETS) as SoundSetId[]).map((id) => (
                        <button key={id} type="button" aria-pressed={soundSet === id} disabled={isMuted}
                                onClick={() => chooseSoundSet(id)} className={`${optionClass(soundSet === id)} disabled:opacity-40`}>
                            {t(`settings.soundSets.${id}`)}
                        </button>
                    ))}
                </div>
                <label className="flex items-start gap-2 mt-3 text-sm text-boxwood-light cursor-pointer" title={t('gameStartAlert.settingHint')}>
                    <input type="checkbox" checked={startAlert} onChange={toggleStartAlert} data-testid="game-start-alert"
                           className="mt-0.5 accent-amber-600"/>
                    <span>
                        {t('gameStartAlert.setting')}
                        <span className="block text-xs text-boxwood/70">{t('gameStartAlert.settingHint')}</span>
                    </span>
                </label>
            </section>

            {token ? (
                <>
                    <section className={sectionClass}>
                        <h2 className={headingClass}><KeyRound size={18} className="text-amber-400"/> {t('settings.password')}</h2>
                        <form onSubmit={handleChangePassword} className="flex flex-col gap-3 max-w-md">
                            <AccountNameField username={username}/>
                            <label className="text-xs text-boxwood/80 flex flex-col gap-1">
                                {t('settings.currentPassword')}
                                <input
                                    type="password"
                                    required
                                    autoComplete="current-password"
                                    value={currentPassword}
                                    onChange={(e) => setCurrentPassword(e.target.value)}
                                    className={inputClass}
                                />
                            </label>
                            <label className="text-xs text-boxwood/80 flex flex-col gap-1">
                                {t('settings.newPassword', {min: MIN_PASSWORD_LENGTH})}
                                <input
                                    type="password"
                                    required
                                    autoComplete="new-password"
                                    value={newPassword}
                                    onChange={(e) => setNewPassword(e.target.value)}
                                    className={inputClass}
                                />
                            </label>
                            <label className="text-xs text-boxwood/80 flex flex-col gap-1">
                                {t('settings.repeatPassword')}
                                <input
                                    type="password"
                                    required
                                    autoComplete="new-password"
                                    value={repeatPassword}
                                    onChange={(e) => setRepeatPassword(e.target.value)}
                                    className={inputClass}
                                />
                            </label>

                            {passwordError && (
                                <div role="alert"
                                     className="text-sm text-red-200 bg-red-950/70 border border-red-800 rounded px-3 py-2">
                                    {renderUiMessage(passwordError, t)}
                                </div>
                            )}
                            {passwordSaved && (
                                <div role="status"
                                     className="text-sm text-emerald-200 bg-emerald-950/60 border border-emerald-700 rounded px-3 py-2 flex items-center gap-2">
                                    <Check size={15}/> {t('settings.passwordChanged')}
                                </div>
                            )}

                            <button
                                type="submit"
                                disabled={isSaving}
                                className={buttonClasses('primary', 'md', 'self-start')}
                            >
                                {t(isSaving ? 'settings.saving' : 'settings.changePassword')}
                            </button>
                        </form>
                        <p className="text-xs text-boxwood/60 mt-3 max-w-md">
                            {t('settings.passwordNote')}
                        </p>
                    </section>

                    <section className={sectionClass}>
                        <h2 className={headingClass}><LogOut size={18} className="text-red-400"/> {t('settings.sessions')}</h2>
                        <p className="text-sm text-boxwood/80 mb-3 max-w-xl">
                            {t('settings.sessionsNote')}
                        </p>
                        <button
                            type="button"
                            onClick={() => void onLogoutEverywhere()}
                            className={buttonClasses('danger', 'md')}
                        >
                            {t('settings.logoutEverywhere')}
                        </button>
                    </section>

                    <section className={sectionClass} data-testid="settings-email">
                        <h2 className={headingClass}><AtSign size={18} className="text-amber-400"/> {t('settings.email')}</h2>
                        <p className="text-sm text-boxwood/80 mb-2 max-w-xl">{t('settings.emailNote')}</p>
                        {guardianCodeSet && (
                            <p className="text-sm text-amber-300 mb-2 max-w-xl" data-testid="settings-email-guardian">{t('settings.emailGuardianNote')}</p>
                        )}
                        <p className="text-sm mb-3" data-testid="settings-email-current">
                            {email ? t('settings.emailCurrent', {email}) : t('settings.emailNone')}
                        </p>
                        <form onSubmit={sendEmailLink} className="flex flex-col gap-2 max-w-sm">
                            <AccountNameField username={username}/>
                            <input type="email" autoComplete="email" value={emailInput} required
                                   onChange={(e) => setEmailInput(e.target.value)} className={inputClass}
                                   placeholder={t(email ? 'settings.emailChange' : 'settings.email')}
                                   data-testid="settings-email-input"/>
                            <input type="password" autoComplete={guardianCodeSet ? 'off' : 'current-password'} value={emailPassword}
                                   onChange={(e) => setEmailPassword(e.target.value)} className={inputClass}
                                   placeholder={t(guardianCodeSet ? 'settings.emailGuardianCode' : 'settings.currentPassword')}
                                   data-testid="settings-email-password"/>
                            <div className="flex flex-wrap gap-2">
                                <button type="submit" disabled={!emailInput.trim() || !emailPassword} data-testid="settings-email-send"
                                        className={buttonClasses('primary', 'md')}>
                                    {t('settings.emailSend')}
                                </button>
                                {email && (
                                    <button type="button" onClick={removeEmail} disabled={!emailPassword} data-testid="settings-email-remove"
                                            className={buttonClasses('secondary', 'md')}>
                                        {t('settings.emailRemove')}
                                    </button>
                                )}
                            </div>
                        </form>
                        {emailNotice && <p className="text-sm text-emerald-300 mt-2" role="status">{renderUiMessage(emailNotice, t)}</p>}
                        {emailError && <p className="text-sm text-red-300 mt-2" role="alert">{renderUiMessage(emailError, t)}</p>}
                    </section>

                    <KidModeSection sectionClass={sectionClass} headingClass={headingClass} inputClass={inputClass}
                                    enabled={kidMode} guardianCodeSet={guardianCodeSet} emailBound={email !== null}
                                    username={username}
                                    onChange={(enabled, codeSet, boundEmail) => {
                                        setKidMode(enabled);
                                        setGuardianCodeSet(codeSet);
                                        setEmail(boundEmail);
                                    }}/>

                    <section className={sectionClass} data-testid="settings-my-data">
                        <h2 className={headingClass}><Download size={18} className="text-amber-400"/> {t('settings.myData')}</h2>
                        <p className="text-sm text-boxwood/80 mb-3 max-w-xl">{t('settings.myDataNote')}</p>
                        <div className="flex flex-wrap gap-2">
                            <button type="button" onClick={() => void downloadMyData()} data-testid="settings-export"
                                    className={buttonClasses('primary', 'md')}>
                                <Download size={15}/> {t('settings.exportData')}
                            </button>
                            <button type="button" data-testid="settings-export-games"
                                    onClick={() => {
                                        setDataError(null);
                                        downloadMyGamesPgn(username ?? null)
                                            .then((count) => {
                                                if (!count) setDataError({key: 'transparency.exportEmpty'});
                                            })
                                            .catch((err) => setDataError(errorMessage(err, 'settings.exportFailed')));
                                    }}
                                    className={buttonClasses('secondary', 'md')}>
                                <Download size={15}/> {t('settings.exportGames')}
                            </button>
                        </div>
                        <form onSubmit={(e) => void deleteAccount(e)} className="mt-5 flex flex-col gap-2 max-w-sm">
                            <AccountNameField username={username}/>
                            <p className="text-sm text-red-200 font-bold flex items-center gap-1.5">
                                <Trash2 size={15}/> {t('settings.deleteAccount')}
                            </p>
                            <p className="text-xs text-boxwood/75">{t('settings.deleteNote')}</p>
                            <input type="password" value={deletePassword}
                                   autoComplete={guardianCodeSet && deleteByGuardian ? 'off' : 'current-password'}
                                   onChange={(e) => setDeletePassword(e.target.value)} className={inputClass}
                                   placeholder={t(guardianCodeSet && deleteByGuardian ? 'settings.emailGuardianCode'
                                       : 'settings.currentPassword')}
                                   data-testid="settings-delete-password"/>
                            {guardianCodeSet && (
                                <label className="text-xs text-boxwood/80 flex items-center gap-2">
                                    <input type="checkbox" checked={deleteByGuardian} data-testid="settings-delete-by-guardian"
                                           onChange={(e) => {
                                               setDeleteByGuardian(e.target.checked);
                                               setDeletePassword('');   // a typed password is never sent as the code
                                           }}/>
                                    {t('settings.deleteByGuardian')}
                                </label>
                            )}
                            <button type="submit" disabled={!deletePassword || isDeleting} data-testid="settings-delete"
                                    className={buttonClasses('danger', 'md', 'self-start')}>
                                {t('settings.deleteAccount')}
                            </button>
                        </form>
                        {dataError && <p className="text-sm text-red-300 mt-2" role="alert">{renderUiMessage(dataError, t)}</p>}
                    </section>
                </>
            ) : (
                <section className={sectionClass}>
                    <p className="text-sm text-boxwood/80">
                        {t('settings.loginToManage')}
                    </p>
                </section>
            )}
        </div>
    );
}
