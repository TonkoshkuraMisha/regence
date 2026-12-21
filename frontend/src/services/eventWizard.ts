// --- FILE: frontend/src/services/eventWizard.ts ---
// The rules of the tournament wizard (task 47.5b; concept - docs/owner-decisions/README.md, section 15.5) as pure
// functions: the presets that fill every step at once, the time controls of each category, the estimated length and the
// request body. The server checks every bound again (src/services/event_rules.py) and answers with a code and the bound;
// these only spare the player a round trip. Components: components/events/EventWizard.tsx.

import {controlMs} from '../config/timeControls';
import {TIEBREAKS} from './events';
import type {EventAudience, EventBody, EventFormat, Tiebreak} from './events';

/** The steps of the wizard, in order. */
export const STEPS = ['event', 'players', 'format', 'control', 'review'] as const;
export type Step = typeof STEPS[number];

/** Time-control categories of the wizard and their ready controls (base minutes, increment seconds). */
export type ControlCategory = 'bullet' | 'blitz' | 'rapid' | 'classical';
export const CONTROLS: Record<ControlCategory, ReadonlyArray<readonly [number, number]>> = {
    bullet: [[1, 0], [1, 1], [2, 1]],
    blitz: [[3, 0], [3, 2], [5, 0], [5, 3]],
    rapid: [[10, 0], [10, 5], [15, 10], [25, 10]],
    classical: [[30, 0], [30, 20], [45, 15]],
};

/** What the wizard holds while the player fills it. */
export interface WizardState {
    title: string;
    description: string;
    format: EventFormat;
    baseMinutes: number;
    incrementSeconds: number;
    /** Local date and time of the start, as an <input type="datetime-local"> gives it. */
    startsAtLocal: string;
    maxPlayers: number;
    minutes: number;
    rounds: number;
    audience: EventAudience;
    audienceRef: number | null;
    invites: string;
    checkinMinutes: number;
    lateRounds: number | null;
    roundGapMinutes: number;
    /** A Swiss's tie-breaks in the order the organiser set (task 47.3); the server's default order to start with. */
    tiebreaks: Tiebreak[];
}

/** A preset fills every step at once; the player changes only what differs. */
export interface Preset {
    key: 'clubFriday' | 'clubCup' | 'bulletHour' | 'rapidSwiss';
    state: Partial<WizardState>;
}
export const PRESETS: readonly Preset[] = [
    {key: 'clubFriday', state: {format: 'swiss', baseMinutes: 3, incrementSeconds: 2, rounds: 5, maxPlayers: 32, checkinMinutes: 10}},
    {key: 'clubCup', state: {format: 'swiss', baseMinutes: 10, incrementSeconds: 5, rounds: 7, maxPlayers: 64, roundGapMinutes: 5}},
    {key: 'bulletHour', state: {format: 'arena', baseMinutes: 1, incrementSeconds: 0, minutes: 60, maxPlayers: 100}},
    {key: 'rapidSwiss', state: {format: 'swiss', baseMinutes: 15, incrementSeconds: 10, rounds: 5, maxPlayers: 16}},
];

/** A local datetime-local value an hour from now, rounded to five minutes (the default start). */
export function defaultStart(now: Date = new Date()): string {
    const start = new Date(now.getTime() + 60 * 60_000);
    start.setMinutes(Math.ceil(start.getMinutes() / 5) * 5, 0, 0);
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${start.getFullYear()}-${pad(start.getMonth() + 1)}-${pad(start.getDate())}T${pad(start.getHours())}:${pad(start.getMinutes())}`;
}

export function initialState(now: Date = new Date()): WizardState {
    return {
        title: '', description: '', format: 'swiss', baseMinutes: 3, incrementSeconds: 2, startsAtLocal: defaultStart(now),
        maxPlayers: 16, minutes: 60, rounds: 5, audience: 'open', audienceRef: null, invites: '', checkinMinutes: 0,
        lateRounds: null, roundGapMinutes: 0, tiebreaks: [...TIEBREAKS],
    };
}

/** The tie-breaks with the one at `index` moved a place up (the first stays first). */
export function moveUp(order: Tiebreak[], index: number): Tiebreak[] {
    if (index <= 0 || index >= order.length) return order;
    const next = [...order];
    [next[index - 1], next[index]] = [next[index], next[index - 1]];
    return next;
}

/** A preset replaces every setting it is about and resets the round settings it does not name (no stale values). */
export function applyPreset(state: WizardState, preset: Preset): WizardState {
    return {...state, checkinMinutes: 0, lateRounds: null, roundGapMinutes: 0, ...preset.state};
}

/** A whole number from an input, within the bounds the input shows (a cleared field is the lower bound). */
export function wholeNumber(value: string, low: number, high: number = Number.MAX_SAFE_INTEGER): number {
    const parsed = Math.trunc(Number(value));
    return Number.isFinite(parsed) ? Math.min(high, Math.max(low, parsed)) : low;
}

/** The start is a real moment (a cleared date field is not). */
export function startValid(state: WizardState): boolean {
    return !Number.isNaN(new Date(state.startsAtLocal).getTime());
}

/** The step to go back to for a refusal of the server, so the player sees what to fix; review - for any other code. */
const STEP_OF_CODE: Record<string, Step> = {
    event_title_invalid: 'event', event_start_invalid: 'event', text_offensive: 'event', event_kid_mode_text: 'event',
    writing_banned: 'event',
    event_players_invalid: 'players', event_invites_invalid: 'players', event_invite_unknown: 'players',
    event_audience_invalid: 'players', event_checkin_invalid: 'players', event_late_rounds_invalid: 'players',
    club_coach_only: 'players', club_not_found: 'players', event_team_only: 'players',
    event_rounds_invalid: 'format', event_length_invalid: 'format', event_round_gap_invalid: 'format',
    event_tiebreaks_invalid: 'format',
    invalid_time_control: 'control',
};
export function stepOf(code: string | undefined): Step {
    return (code && STEP_OF_CODE[code]) || 'review';
}

/** The server's code of a shown refusal (its catalog key is serverErrors.<code>); undefined for any other message. */
export function refusalCode(message: { key?: string } | { text: string }): string | undefined {
    const key = 'key' in message ? message.key : undefined;
    return key?.startsWith('serverErrors.') ? key.slice('serverErrors.'.length) : undefined;
}

/** The category of a control by the expected game length - the same rule as the server's classify_time_control. */
export function categoryOf(baseMinutes: number, incrementSeconds: number): ControlCategory {
    const estimate = baseMinutes * 60 + 40 * incrementSeconds;
    if (estimate < 180) return 'bullet';
    if (estimate < 480) return 'blitz';
    if (estimate < 1500) return 'rapid';
    return 'classical';
}

/** How long the tournament runs, minutes: an arena its own length; a Swiss every round a full game plus the pause. */
export function estimatedMinutes(state: WizardState): number {
    if (state.format === 'arena') return state.minutes;
    const game = (2 * (state.baseMinutes * 60 + 40 * state.incrementSeconds)) / 60;
    return Math.round(state.rounds * game + Math.max(0, state.rounds - 1) * state.roundGapMinutes);
}

/** The invited usernames from the free list: split by commas, spaces or lines, without blanks and repeats. */
export function inviteNames(text: string): string[] {
    const seen = new Set<string>();
    return text.split(/[\s,;]+/).map((name) => name.trim()).filter((name) => {
        const key = name.toLowerCase();
        if (!name || seen.has(key)) return false;
        seen.add(key);
        return true;
    });
}

/**
 * The request body of POST /events; the start goes as ISO with the zone (a naive time is refused by the server), so the
 * caller checks startValid first. Counts are whole numbers; late entry never reaches past the last round but one. A
 * child sends no description (the server would refuse it; the field is hidden in kid mode).
 */
export function buildBody(state: WizardState, kid = false): EventBody {
    const swiss = state.format === 'swiss';
    const rounds = Math.trunc(state.rounds);
    return {
        format: state.format,
        title: state.title.trim(),
        description: kid ? '' : state.description.trim(),
        base_time_ms: controlMs(state.baseMinutes, state.incrementSeconds).baseMs,
        increment_ms: controlMs(state.baseMinutes, state.incrementSeconds).incrementMs,
        starts_at: new Date(state.startsAtLocal).toISOString(),
        max_players: Math.trunc(state.maxPlayers),
        minutes: swiss ? 0 : Math.trunc(state.minutes),
        rounds: swiss ? rounds : 0,
        audience: state.audience,
        audience_ref: state.audience === 'club' || state.audience === 'team' ? state.audienceRef : null,
        invites: state.audience === 'invited' ? inviteNames(state.invites) : [],
        checkin_minutes: swiss ? Math.trunc(state.checkinMinutes) : 0,
        late_rounds: swiss && state.lateRounds !== null ? Math.max(0, Math.min(Math.trunc(state.lateRounds), rounds - 1)) : null,
        round_gap_s: swiss ? Math.round(state.roundGapMinutes * 60) : 0,
        tiebreaks: swiss ? state.tiebreaks : [],
    };
}
