// --- FILE: frontend/src/i18n/index.tsx ---
// Current language and translation. The language is a module store (useSyncExternalStore), not a React context: translation
// is needed outside components too (WebSocket service, sounds, configs), and components work without a provider wrapper -
// including in tests where they are rendered one by one.

import {Fragment, useMemo, useSyncExternalStore, type ReactNode} from 'react';
import {
    detectLanguage,
    interpolate,
    interpolateParts,
    isLanguage,
    isPlural,
    lookup,
    selectPlural,
    type Language,
    type Params,
    type PluralKey,
    type TextKey,
} from './core';
import {formatDate, formatNumber, type DateStyle, type DateValue} from './format';
import {en, type Messages} from './messages/en';
import {reloadIfStaleChunk} from '../services/staleBundle';

export * from './core';
export {LANGUAGE_NATIVE_NAMES, LANGUAGE_SHORT_LABELS} from './messages/languageNames';
export {DATE_STYLES, dayKey, formatDate, formatNumber, type DateStyle, type DateValue} from './format';
export type {Messages};

/**
 * The loaded catalogs (task 36.13). English is in the first bundle - the default language and the fallback for a missing
 * key; every other catalog is a separate chunk, loaded when that language is chosen (setLanguage) or, for the stored
 * language, before the first paint (main.tsx awaits loadCatalog), so the page never flashes English first.
 */
export const CATALOGS: Partial<Record<Language, Messages>> & { en: Messages } = {en};

/** How each non-English catalog is fetched: a dynamic import, i.e. its own chunk (exported for tests that fail one). */
export const CATALOG_LOADERS: Partial<Record<Language, () => Promise<Messages>>> = {
    uk: () => import('./messages/uk').then((module) => module.uk),
};

/** Whether a language's catalog is here already. */
export function catalogLoaded(language: Language): boolean {
    return CATALOGS[language] !== undefined;
}

/** Fetch a language's catalog once (a no-op for English or one already loaded). */
export async function loadCatalog(language: Language): Promise<void> {
    if (catalogLoaded(language)) return;
    const loader = CATALOG_LOADERS[language];
    if (loader) CATALOGS[language] = await loader();
}

/** Every catalog (tests and tools that walk all languages). */
export async function loadAllCatalogs(): Promise<void> {
    await Promise.all((Object.keys(CATALOG_LOADERS) as Language[]).map(loadCatalog));
}

export type MessageKey = TextKey<Messages>;
export type MessagePluralKey = PluralKey<Messages>;

export const LANGUAGE_STORAGE_KEY = 'regence_language';

function readStoredLanguage(): Language | null {
    try {
        const stored = localStorage.getItem(LANGUAGE_STORAGE_KEY);
        return isLanguage(stored) ? stored : null;
    } catch {
        return null;
    }
}

/** The browser's languages, most preferred first; empty where there is no navigator. */
function browserLanguages(): readonly string[] {
    if (typeof navigator === 'undefined') return [];
    if (navigator.languages?.length) return navigator.languages;
    return navigator.language ? [navigator.language] : [];
}

/**
 * The language a link asks for (?lang=uk, task 48.11): the hreflang alternates of every page point at it (PageHead,
 * task 48.25), so a search engine or a shared link shows that language. It never overrides the player's own stored
 * choice and is not stored.
 */
function readUrlLanguage(): Language | null {
    if (typeof window === 'undefined') return null;
    const asked = new URLSearchParams(window.location.search).get('lang');
    return isLanguage(asked) ? asked : null;
}

// The player's own choice (stored by setLanguage) wins; then a language the link asks for (?lang=). Without either, the
// first visit follows the browser: Ukrainian for
// a browser set to Ukrainian, English for every other language (owner decisions: English by default - 22.11; Ukrainian
// for Ukrainian browsers - 06.12.2026, task 41.23, because a page left in English makes the browser offer its own
// translation, which broke the page - 41.22). The guess is not stored, so it follows the browser until the player picks.
let currentLanguage: Language = readStoredLanguage() ?? readUrlLanguage() ?? detectLanguage(browserLanguages());
const listeners = new Set<() => void>();

function applyDocumentLanguage(language: Language) {
    if (typeof document !== 'undefined') document.documentElement.lang = language;
}

applyDocumentLanguage(currentLanguage);

export function getLanguage(): Language {
    return currentLanguage;
}

/** The language asked for last: a catalog that arrives after the player chose another language does not switch. */
let requestedLanguage: Language = currentLanguage;

function switchTo(language: Language): void {
    if (currentLanguage === language) return;
    currentLanguage = language;
    applyDocumentLanguage(language);
    listeners.forEach((listener) => listener());
}

export function setLanguage(language: Language, {persist = true}: { persist?: boolean } = {}): void {
    if (persist) {
        try {
            localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
        } catch {
            // private mode or storage blocked - the language just will not be remembered
        }
    }
    requestedLanguage = language;
    if (catalogLoaded(language)) {
        switchTo(language);
        return;
    }
    // The catalog is fetched first; the page keeps its language until it is here (no half-translated screen). A catalog a
    // release removed reloads the page onto the new one, which starts in the language just stored (task 39.176); any
    // other failure keeps the page in its language.
    loadCatalog(language).then(() => {
        if (requestedLanguage === language) switchTo(language);
    }, (err: unknown) => {
        if (!reloadIfStaleChunk(err)) console.warn(`Language catalog ${language} did not load:`, err);
    });
}

/**
 * Fetches the stored language's catalog before the first paint (main.tsx; task 36.13: only it is fetched, and English
 * never flashes first) and resolves whether to paint. A catalog a release removed reloads the page onto the new release
 * instead (task 39.176); any other failure, or that reload spent within its guard, starts the page in English rather
 * than not at all, and the stored choice stays for the next visit.
 */
export async function loadStartCatalog(): Promise<boolean> {
    try {
        await loadCatalog(getLanguage());
    } catch (err) {
        if (reloadIfStaleChunk(err)) return false;
        console.warn('Language catalog did not load, starting in English:', err);
        setLanguage('en', {persist: false});
    }
    return true;
}

export function subscribeLanguage(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
}

function reportMissing(language: Language, key: string) {
    if (import.meta.env.DEV) console.error(`[i18n] missing message "${key}" for language ${language}`);
}

export function translate(language: Language, key: MessageKey, params?: Params): string {
    const catalog = CATALOGS[language];
    if (!catalog) return translate('en', key, params);  // not loaded yet: English, not a "missing" report
    const value = lookup(catalog, key);
    if (typeof value === 'string') return interpolate(value, params);
    reportMissing(language, key);
    const fallback = lookup(CATALOGS.en, key);
    return typeof fallback === 'string' ? interpolate(fallback, params) : key;
}

/** The form of a plural message for the count, before substitution; the key itself when no catalog has the message. */
function pluralTemplate(language: Language, key: MessagePluralKey, count: number): string {
    const value = lookup(CATALOGS[language] ?? CATALOGS.en, key);
    const message = isPlural(value) ? value : lookup(CATALOGS.en, key);
    if (!isPlural(message)) {
        reportMissing(language, key);
        return key;
    }
    return selectPlural(language, message, count);
}

export function translatePlural(language: Language, key: MessagePluralKey, count: number, params?: Params): string {
    return interpolate(pluralTemplate(language, key, count), {count, ...params});
}

/** Translation in the current language - for code outside components. In components use useI18n() to re-render on change. */
export function t(key: MessageKey, params?: Params): string {
    return translate(currentLanguage, key, params);
}

export function tp(key: MessagePluralKey, count: number, params?: Params): string {
    return translatePlural(currentLanguage, key, count, params);
}

export interface I18n {
    language: Language;
    t: (key: MessageKey, params?: Params) => string;
    tp: (key: MessagePluralKey, count: number, params?: Params) => string;
    /** A message with elements substituted (links, emphasis): the whole sentence stays in the catalog. */
    rich: (key: MessageKey, params: Record<string, ReactNode | string | number>) => ReactNode;
    /**
     * rich for a plural message: the form is chosen by the count, and {count} may itself be an element (a bold figure
     * before its word, task 44.2); without one in params the count is plain text.
     */
    richPlural: (key: MessagePluralKey, count: number, params?: Record<string, ReactNode | string | number>) => ReactNode;
    /** A date in the language's text, by a style of the registry (i18n/format.ts). */
    date: (value: DateValue, style: DateStyle) => string;
    /** A number with the language's digit grouping. */
    number: (value: number) => string;
    setLanguage: (language: Language) => void;
}

export function makeI18n(language: Language): I18n {
    return {
        language,
        t: (key, params) => translate(language, key, params),
        tp: (key, count, params) => translatePlural(language, key, count, params),
        rich: (key, params) => {
            const template = translate(language, key);
            const parts = interpolateParts<ReactNode>(template, params);
            return parts.map((part, index) => <Fragment key={index}>{part}</Fragment>);
        },
        richPlural: (key, count, params) => {
            const parts = interpolateParts<ReactNode>(pluralTemplate(language, key, count), {count, ...params});
            return parts.map((part, index) => <Fragment key={index}>{part}</Fragment>);
        },
        date: (value, style) => formatDate(language, value, style),
        number: (value) => formatNumber(language, value),
        setLanguage,
    };
}

export function useI18n(): I18n {
    const language = useSyncExternalStore(subscribeLanguage, getLanguage, getLanguage);
    return useMemo(() => makeI18n(language), [language]);
}

/**
 * Message for display: a catalog key with parameters (translated on every display - hence also after a language
 * change) or text as is (a name sent by the server, or error text whose code the client does not know yet).
 * A parameter can itself be a message: "The bot could not make a move: {detail}", where detail is a server error.
 */
export type UiMessage = { key: MessageKey; params?: Record<string, MessageParam> } | { text: string };

export type MessageParam = string | number | UiMessage;

export function uiMessage(key: MessageKey, params?: Record<string, MessageParam>): UiMessage {
    return params ? {key, params} : {key};
}

/** Whether such a string key exists in the catalog (reference - English): for codes that came from the server. */
export function hasMessage(key: string): key is MessageKey {
    return typeof lookup(CATALOGS.en, key) === 'string';
}

export function renderUiMessage(message: UiMessage, translateFn: I18n['t']): string {
    if ('text' in message) return message.text;
    if (!message.params) return translateFn(message.key);
    const rendered: Params = {};
    for (const [name, param] of Object.entries(message.params)) {
        rendered[name] = typeof param === 'object' ? renderUiMessage(param, translateFn) : param;
    }
    return translateFn(message.key, rendered);
}
