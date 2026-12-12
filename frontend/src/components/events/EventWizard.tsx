// --- FILE: frontend/src/components/events/EventWizard.tsx ---
// The wizard that announces a custom tournament (task 47.5b; concept - docs/owner-decisions/README.md, section 15.5):
// presets fill every step at once, then five steps - the event (name, description), who plays (audience, cap, check-in,
// late entry), the format (Swiss rounds and pause, or the arena's length), the time control (a category and its ready
// controls, or one's own) and the review in plain words before publishing. The rules are services/eventWizard.ts; the
// server checks every bound again and answers with a code and the bound (src/services/event_rules.py). A child in kid
// mode sees no text fields: the server names the tournament itself.

import {useEffect, useState} from 'react';
import {useNavigate} from 'react-router-dom';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {clubsApi} from '../../services/clubs';
import type {ClubCard} from '../../services/clubs';
import {eventsApi} from '../../services/events';
import type {EventAudience} from '../../services/events';
import {
    applyPreset, buildBody, categoryOf, CONTROLS, estimatedMinutes, initialState, inviteNames, PRESETS, refusalCode, startValid, stepOf,
    moveUp, STEPS, wholeNumber,
} from '../../services/eventWizard';
import type {ControlCategory, Step, WizardState} from '../../services/eventWizard';
import {useKidMode} from '../../services/kidMode';
import {teamsApi} from '../../services/teams';
import {showFailure} from '../../services/failures';
import {buttonClasses} from '../ui/Button';

const AUDIENCES: readonly EventAudience[] = ['open', 'club', 'team', 'invited', 'code'];

// Text, number and date fields; scheme-dark draws the browser's own parts (number spinners, the date picker icon) dark,
// as the site's selects are (index.css).
const field = 'field';
// Radio buttons in the site's amber, as the other native choices of the site (owner, 13.12: no browser-blue controls).
const choice = 'accent-amber-600 scheme-dark cursor-pointer disabled:cursor-not-allowed';

export function EventWizard() {
    const {t, tp, date} = useI18n();
    const kid = useKidMode();
    const navigate = useNavigate();
    const [state, setState] = useState<WizardState>(() => initialState());
    const [step, setStep] = useState<Step>('event');
    const [error, setError] = useState<UiMessage | null>(null);
    const [clubs, setClubs] = useState<ClubCard[]>([]);
    const [team, setTeam] = useState<{ id: number; name: string } | null>(null);
    const set = (patch: Partial<WizardState>) => setState((current) => ({...current, ...patch}));

    useEffect(() => {
        // The clubs and the team the entry may be limited to: a failure is said (task 48.12), not shown as "none".
        clubsApi.mine().then((r) => setClubs(r.coached)).catch(showFailure('common.noConnection'));
        teamsApi.mine().then((r) => setTeam(r.team ? {id: r.team.id, name: r.team.name} : null))
            .catch(showFailure('common.noConnection'));
    }, []);

    const index = STEPS.indexOf(step);
    const category = categoryOf(state.baseMinutes, state.incrementSeconds);
    const [busy, setBusy] = useState(false);
    const canPublish = startValid(state) && !busy;
    const publish = () => {
        if (!canPublish) return;
        setError(null);
        setBusy(true);
        eventsApi.create(buildBody(state, kid)).then((made) => navigate(`/events/${made.id}`)).catch((err) => {
            const shown = errorMessage(err, 'common.networkError');
            setError(shown);
            // Back to the step the refusal is about, so the player sees what to fix (the message stays on top).
            setStep(stepOf(refusalCode(shown)));
        }).finally(() => setBusy(false));
    };

    return (
        <div className="w-full max-w-2xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="event-wizard">
            <h1 className="text-2xl font-bold text-amber-200">{t('events.wizard.title')}</h1>
            <section className="flex flex-wrap gap-2" aria-label={t('events.wizard.presets')}>
                {PRESETS.map((preset) => (
                    <button key={preset.key} type="button" onClick={() => setState((s) => applyPreset(s, preset))}
                            data-testid={`preset-${preset.key}`}
                            className="px-3 py-1.5 rounded border border-amber-600 text-sm text-amber-200 hover:border-amber-400">
                        {t(`events.presets.${preset.key}`)}
                    </button>
                ))}
            </section>
            {error && <p role="alert" className="text-sm text-rose-300" data-testid="wizard-error">{renderUiMessage(error, t)}</p>}
            <nav aria-label={t('events.wizard.stepsLabel')}><ol className="flex flex-wrap gap-2 text-sm">
                {STEPS.map((s, i) => (
                    <li key={s}>
                        <button type="button" onClick={() => setStep(s)} aria-current={s === step ? 'step' : undefined}
                                className={s === step ? 'text-amber-200 font-bold' : 'text-boxwood/70'}>
                            {i + 1}. {t(`events.wizard.steps.${s}`)}
                        </button>
                    </li>
                ))}
            </ol></nav>

            {step === 'event' && (
                <div className="flex flex-col gap-3">
                    {kid ? <p className="text-sm text-boxwood/80" data-testid="wizard-kid-note">{t('events.wizard.kidNote')}</p> : (
                        <>
                            <label className="flex flex-col gap-1">{t('events.wizard.name')}
                                <input value={state.title} maxLength={60} onChange={(e) => set({title: e.target.value})}
                                       data-testid="wizard-title" className={field}/>
                            </label>
                            <label className="flex flex-col gap-1">{t('events.wizard.description')}
                                <textarea value={state.description} maxLength={1000} rows={4}
                                          onChange={(e) => set({description: e.target.value})} className={field}/>
                            </label>
                        </>
                    )}
                    <label className="flex flex-col gap-1">{t('events.wizard.start')}
                        <input type="datetime-local" value={state.startsAtLocal} onChange={(e) => set({startsAtLocal: e.target.value})}
                               data-testid="wizard-start" className={field}/>
                    </label>
                </div>
            )}

            {step === 'players' && (
                <div className="flex flex-col gap-3">
                    <fieldset className="flex flex-col gap-1">
                        <legend>{t('events.wizard.who')}</legend>
                        {AUDIENCES.map((audience) => {
                            // A club needs a club the player coaches, a team needs the player's team: otherwise shown dimmed.
                            const unavailable = (audience === 'club' && clubs.length === 0) || (audience === 'team' && !team);
                            return (
                                <label key={audience} className={`flex items-center gap-2 ${unavailable ? 'opacity-50' : ''}`}>
                                    <input type="radio" name="audience" checked={state.audience === audience} disabled={unavailable}
                                           onChange={() => set({audience, audienceRef: audience === 'club' ? clubs[0]?.id ?? null
                                               : audience === 'team' ? team?.id ?? null : null})}
                                           data-testid={`audience-${audience}`} className={choice}/>
                                    {t(`events.audiences.${audience}`)}
                                </label>
                            );
                        })}
                    </fieldset>
                    {state.audience === 'club' && clubs.length > 1 && (
                        <select value={state.audienceRef ?? ''} onChange={(e) => set({audienceRef: Number(e.target.value)})} className={field}
                                aria-label={t('events.wizard.clubLabel')}>
                            {clubs.map((club) => <option key={club.id} value={club.id}>{club.name}</option>)}
                        </select>
                    )}
                    {state.audience === 'invited' && (
                        <label className="flex flex-col gap-1">{t('events.wizard.invites')}
                            <textarea value={state.invites} rows={3} onChange={(e) => set({invites: e.target.value})}
                                      data-testid="wizard-invites" className={field}/>
                            <span className="text-xs text-boxwood/70">{t('events.wizard.invitesCount', {n: inviteNames(state.invites).length})}</span>
                        </label>
                    )}
                    <label className="flex flex-col gap-1">{t('events.wizard.maxPlayers')}
                        <input type="number" min={2} value={state.maxPlayers} onChange={(e) => set({maxPlayers: wholeNumber(e.target.value, 2, 500)})}
                               data-testid="wizard-max" className={field}/>
                    </label>
                    {state.format === 'swiss' && (
                        <>
                            <label className="flex flex-col gap-1">{t('events.wizard.checkin')}
                                <input type="number" min={0} max={60} value={state.checkinMinutes}
                                       onChange={(e) => set({checkinMinutes: wholeNumber(e.target.value, 0, 60)})} className={field}/>
                            </label>
                            <label className="flex flex-col gap-1">{t('events.wizard.late')}
                                <input type="number" min={0} max={Math.max(0, state.rounds - 1)}
                                       value={state.lateRounds ?? Math.floor(state.rounds / 2)}
                                       onChange={(e) => set({lateRounds: wholeNumber(e.target.value, 0, Math.max(0, state.rounds - 1))})} className={field}/>
                            </label>
                        </>
                    )}
                </div>
            )}

            {step === 'format' && (
                <div className="flex flex-col gap-3">
                    <fieldset className="flex flex-col gap-1">
                        <legend className="sr-only">{t('events.wizard.formatLabel')}</legend>
                        {(['swiss', 'arena'] as const).map((format) => (
                            <label key={format} className="flex items-start gap-2">
                                <input type="radio" name="format" checked={state.format === format} onChange={() => set({format})}
                                       data-testid={`format-${format}`} className={`${choice} mt-1`}/>
                                <span><b>{t(`events.formats.${format}`)}</b> — {t(`events.formats.${format}About`)}</span>
                            </label>
                        ))}
                    </fieldset>
                    {state.format === 'swiss' ? (
                        <>
                            <label className="flex flex-col gap-1">{t('events.wizard.rounds')}
                                <input type="number" min={3} max={15} value={state.rounds} onChange={(e) => set({rounds: wholeNumber(e.target.value, 3, 15)})}
                                       data-testid="wizard-rounds" className={field}/>
                            </label>
                            <label className="flex flex-col gap-1">{t('events.wizard.gap')}
                                <input type="number" min={0} max={30} value={state.roundGapMinutes}
                                       onChange={(e) => set({roundGapMinutes: wholeNumber(e.target.value, 0, 30)})} className={field}/>
                            </label>
                            <div className="flex flex-col gap-1" data-testid="wizard-tiebreaks">
                                <span>{t('events.wizard.tiebreaks')}</span>
                                <ol className="flex flex-col gap-1 list-decimal pl-6">
                                    {state.tiebreaks.map((code, i) => (
                                        <li key={code}>
                                            <span className="inline-flex items-center gap-2">
                                                {t(`events.tiebreaks.${code}`)}
                                                {i > 0 && (
                                                    <button type="button" onClick={() => set({tiebreaks: moveUp(state.tiebreaks, i)})}
                                                            aria-label={t('events.wizard.tiebreakUp', {name: t(`events.tiebreaks.${code}`)})}
                                                            data-testid={`tiebreak-up-${code}`}
                                                            className="px-1.5 rounded border border-acacia-dark text-amber-300">↑</button>
                                                )}
                                            </span>
                                        </li>
                                    ))}
                                </ol>
                            </div>
                        </>
                    ) : (
                        <label className="flex flex-col gap-1">{t('events.wizard.length')}
                            <input type="number" min={20} max={180} value={state.minutes} onChange={(e) => set({minutes: wholeNumber(e.target.value, 20, 180)})}
                                   data-testid="wizard-minutes" className={field}/>
                        </label>
                    )}
                </div>
            )}

            {step === 'control' && (
                <div className="flex flex-col gap-3">
                    {(Object.keys(CONTROLS) as ControlCategory[]).map((name) => (
                        <div key={name} className="flex flex-wrap items-center gap-2">
                            <span className={`w-28 ${name === category ? 'text-amber-200 font-bold' : ''}`}>{t(`events.categories.${name}`)}</span>
                            {CONTROLS[name].map(([base, inc]) => (
                                <button key={`${base}+${inc}`} type="button" onClick={() => set({baseMinutes: base, incrementSeconds: inc})}
                                        data-testid={`control-${base}-${inc}`}
                                        className={`px-2 py-1 rounded border font-mono ${state.baseMinutes === base && state.incrementSeconds === inc
                                            ? 'border-amber-400 text-amber-200' : 'border-acacia-dark'}`}>
                                    {base}+{inc}
                                </button>
                            ))}
                        </div>
                    ))}
                    <div className="flex flex-wrap items-end gap-2">
                        <label className="flex flex-col gap-1">{t('events.wizard.baseMinutes')}
                            <input type="number" min={0.5} step={0.5} value={state.baseMinutes}
                                   onChange={(e) => set({baseMinutes: Math.max(0.5, Math.round((Number(e.target.value) || 0) * 2) / 2)})} className={field}/>
                        </label>
                        <label className="flex flex-col gap-1">{t('events.wizard.increment')}
                            <input type="number" min={0} max={60} value={state.incrementSeconds}
                                   onChange={(e) => set({incrementSeconds: wholeNumber(e.target.value, 0, 60)})} className={field}/>
                        </label>
                    </div>
                    <p className="text-sm text-boxwood/80" data-testid="wizard-category">{t('events.wizard.categoryIs', {category: t(`events.categories.${category}`)})}</p>
                </div>
            )}

            {step === 'review' && (
                <div className="flex flex-col gap-2" data-testid="wizard-review">
                    <p>{t(state.format === 'swiss' ? 'events.wizard.summarySwiss' : 'events.wizard.summaryArena', {
                        rounds: tp('events.rounds', state.rounds), minutes: state.minutes, control: `${state.baseMinutes}+${state.incrementSeconds}`,
                        category: t(`events.categories.${category}`), players: state.maxPlayers,
                        audience: t(`events.audiences.${state.audience}`), length: estimatedMinutes(state),
                    })}</p>
                    {startValid(state) && <p className="text-sm text-boxwood/80">{date(state.startsAtLocal, 'numericDateTime')}</p>}
                    {!startValid(state) && <p className="text-sm text-rose-300" data-testid="wizard-bad-start">{t('events.wizard.badStart')}</p>}
                    <button type="button" onClick={publish} disabled={!canPublish} data-testid="wizard-publish"
                            className={buttonClasses('primary', 'lg', 'self-start')}>{t('events.wizard.publish')}</button>
                </div>
            )}

            <div className="flex justify-between">
                <button type="button" disabled={index === 0} onClick={() => setStep(STEPS[index - 1])}
                        className="text-sm text-amber-300 disabled:opacity-40">{t('events.wizard.back')}</button>
                {index < STEPS.length - 1 && (
                    <button type="button" onClick={() => setStep(STEPS[index + 1])} data-testid="wizard-next"
                            className="px-3 py-1.5 rounded border border-amber-600 text-amber-200">{t('events.wizard.next')}</button>
                )}
            </div>
        </div>
    );
}
