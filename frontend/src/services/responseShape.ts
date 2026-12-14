// --- FILE: frontend/src/services/responseShape.ts ---
// Checks of a server response's shape (task 48.16): small guards a service combines to describe what it expects from an
// endpoint, so http.ts (apiChecked) can refuse an answer that does not fit before a component reads it. Without them a
// response was taken on faith (`as T`) and an unexpected field broke the page in the middle of a game. A guard checks only
// the fields the client reads; extra fields the server adds are allowed, so a newer server never breaks an older client.

/** A guard: whether the value fits the type. */
export type Guard<T> = (value: unknown) => value is T;

export const isNumber: Guard<number> = (value): value is number => typeof value === 'number' && Number.isFinite(value);
export const isString: Guard<string> = (value): value is string => typeof value === 'string';
export const isBoolean: Guard<boolean> = (value): value is boolean => typeof value === 'boolean';

/** A plain object (not null, not an array). */
export function isRecord(value: unknown): value is Record<string, unknown> {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}

/** The value or null. */
export function nullable<T>(guard: Guard<T>): Guard<T | null> {
    return (value): value is T | null => value === null || guard(value);
}

/** An array whose every item fits. */
export function arrayOf<T>(guard: Guard<T>): Guard<T[]> {
    return (value): value is T[] => Array.isArray(value) && value.every(guard);
}

/** An object used as a map (a JSON dict keyed by codes or names) whose every value fits. */
export function recordOf<T>(guard: Guard<T>): Guard<Record<string, T>> {
    return (value): value is Record<string, T> => isRecord(value) && Object.values(value).every(guard);
}

/**
 * Field guards of an object, by field name. A field typed as a union of words (a status, a format) is checked as a string:
 * a word a newer server adds must not make an older client refuse the whole answer.
 */
type FieldGuards<T> = {[K in keyof T]?: Guard<unknown>};

/**
 * An object with these fields. `required` fields must be present and fit, `optional` ones may be missing; a field the
 * guards do not name is not checked.
 */
export function shape<T extends object>(required: FieldGuards<T>, optional: FieldGuards<T> = {}): Guard<T> {
    return (value): value is T => {
        if (!isRecord(value)) return false;
        for (const [key, guard] of Object.entries(required) as [string, Guard<unknown>][]) {
            if (!guard(value[key])) return false;
        }
        for (const [key, guard] of Object.entries(optional) as [string, Guard<unknown>][]) {
            if (value[key] !== undefined && !guard(value[key])) return false;
        }
        return true;
    };
}
