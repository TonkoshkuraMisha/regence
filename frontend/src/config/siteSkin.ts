// --- FILE: frontend/src/config/siteSkin.ts ---
// Site colours as skins (owner decision 14.12.2026: the palette of 13.12.2026 looked worse than the one before it, so the
// earlier palette is back as the default and the newer one stays as a choice). A skin is the attribute data-skin on
// <html>; styles/siteSkins.css holds the token values of each skin ([data-skin="..."] blocks under @layer base), so every
// page follows without its own code. That stylesheet is a chunk of its own, loaded only for a skin other than the default
// (and by the settings' previews), and the first render waits for it (main.tsx) - thirteen skins do not weigh on every
// first load, and nothing flickers. The choice lives in this browser's localStorage (key regence_site_skin) like the other
// appearance settings (pageBackground.ts, boardAppearance.ts) and is applied at startup (main.tsx) and from the settings.
// A new skin is one entry in SITE_SKINS, one block in index.css and its name and note in the catalogs
// (settings.siteSkins, settings.siteSkinNotes); a skin with its own heading face also has an entry in SKIN_FONTS.

/** The skins, in the order the settings show them; the first is the default. */
// Task 48.21 (owner request 15.12.2026): four more - forest, slate, midnight and high contrast; and (owner, 22.12.2026: "at
// least ten, in different design and art styles") seven style skins that also set the headings' face and the corners:
// Art Deco, Bauhaus, Nordic, ink and vermilion, illuminated manuscript, terminal, royal velvet. Each passes the contrast
// floor of siteSkin.test.ts (WCAG AA for every text token on every surface, AAA for the high-contrast skin).
export const SITE_SKINS = [
    'classic', 'calm', 'forest', 'slate', 'midnight', 'contrast',
    'deco', 'bauhaus', 'nordic', 'sumi', 'manuscript', 'terminal', 'royal',
] as const;
export type SiteSkin = (typeof SITE_SKINS)[number];

/** "Classic wood" - the palette the site had before 13.12.2026. */
export const DEFAULT_SITE_SKIN: SiteSkin = SITE_SKINS[0];

const SKIN_KEY = 'regence_site_skin';

/**
 * The heading faces of the style skins (free fonts, SIL OFL 1.1, ATTRIBUTION.md): each is its own CSS chunk, loaded
 * only when that skin is put on the page or its preview is shown - the first load of the site does not grow (the
 * budget of scripts/check-bundle-size.mjs). index.css names the same family in the skin's --font-serif.
 */
export const SKIN_FONTS: Partial<Record<SiteSkin, () => Promise<unknown>>> = {
    deco: () => import('@fontsource-variable/playfair-display'),
    royal: () => import('@fontsource-variable/playfair-display'),
    bauhaus: () => import('@fontsource-variable/jost'),
    nordic: () => import('@fontsource-variable/nunito'),
    sumi: () => import('@fontsource-variable/lora'),
    manuscript: () => import('@fontsource-variable/cormorant-garamond'),
    terminal: () => import('@fontsource-variable/jetbrains-mono'),
};

let skinStyles: Promise<void> | null = null;

/** Loads the skins' stylesheet once (a failed load is tried again next time; meanwhile the default colours show). */
export function loadSkinStyles(): Promise<void> {
    skinStyles ??= import('../styles/siteSkins.css').then(() => undefined, () => {
        skinStyles = null;
    });
    return skinStyles;
}

/** Loads a skin's heading face, if it has one; a failed load leaves the fallback fonts of its stack. */
export function loadSkinFont(skin: SiteSkin): void {
    SKIN_FONTS[skin]?.().catch(() => {
        // Offline or a stale chunk: the headings use the next font of the skin's stack.
    });
}

function isSiteSkin(value: string | null): value is SiteSkin {
    return (SITE_SKINS as readonly string[]).includes(value ?? '');
}

/** The skin chosen in this browser; the default when nothing (or something unknown) is saved. */
export function getSavedSiteSkin(): SiteSkin {
    let saved: string | null = null;
    try {
        saved = localStorage.getItem(SKIN_KEY);
    } catch {
        // Storage unavailable (private mode, a sandboxed frame): the default skin.
    }
    return isSiteSkin(saved) ? saved : DEFAULT_SITE_SKIN;
}

/**
 * Paints the page with the skin (at startup and on a settings change); persist - also remember the choice. Resolves when
 * the skin's colours are in the page (at once for the default skin, after the skins' stylesheet for the others); it
 * never rejects.
 */
export function applySiteSkin(skin: SiteSkin = getSavedSiteSkin(), persist = false): Promise<void> {
    if (persist) {
        try {
            localStorage.setItem(SKIN_KEY, skin);
        } catch {
            // Storage unavailable - the skin still changes until reload.
        }
    }
    if (typeof document === 'undefined') return Promise.resolve();
    loadSkinFont(skin);
    document.documentElement.dataset.skin = skin;
    return skin === DEFAULT_SITE_SKIN ? Promise.resolve() : loadSkinStyles();
}
