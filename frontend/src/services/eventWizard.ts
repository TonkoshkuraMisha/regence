// --- FILE: frontend/src/services/eventWizard.ts ---
// The rules of the tournament wizard (task 47.5b; concept - docs/owner-decisions/README.md, section 15.5) as pure
// functions: the presets that fill every step at once, the time controls of each category, the estimated length and the
// request body. The server checks every bound again (src/services/event_rules.py) and answers with a code and the bound;
// these only spare the player a round trip. Components: components/events/EventWizard.tsx.

import type {EventAudience, EventBody, EventFormat} from './events';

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
        lateRounds: null, roundGapMinutes: 0,
    };
}

export function applyPreset(state: WizardState, preset: Preset): WizardState {
    return {...state, ...preset.state};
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

/** The request body of POST /events; the start goes as ISO with the zone (a naive time is refused by the server). */
export function buildBody(state: WizardState): EventBody {
    const swiss = state.format === 'swiss';
    return {
        format: state.format,
        title: state.title.trim(),
        description: state.description.trim(),
        base_time_ms: Math.round(state.baseMinutes * 60_000),
        increment_ms: Math.round(state.incrementSeconds * 1000),
        starts_at: new Date(state.startsAtLocal).toISOString(),
        max_players: state.maxPlayers,
        minutes: swiss ? 0 : state.minutes,
        rounds: swiss ? state.rounds : 0,
        audience: state.audience,
        audience_ref: state.audience === 'club' || state.audience === 'team' ? state.audienceRef : null,
        invites: state.audience === 'invited' ? inviteNames(state.invites) : [],
        checkin_minutes: swiss ? state.checkinMinutes : 0,
        late_rounds: swiss ? state.lateRounds : null,
        round_gap_s: swiss ? state.roundGapMinutes * 60 : 0,
    };
}
