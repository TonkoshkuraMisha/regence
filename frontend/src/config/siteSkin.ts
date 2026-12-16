// --- FILE: frontend/src/config/siteSkin.ts ---
// Site colours as skins (owner decision 14.12.2026: the palette of 13.12.2026 looked worse than the one before it, so the
// earlier palette is back as the default and the newer one stays as a choice). A skin is the attribute data-skin on
// <html>; index.css holds the token values of each skin ([data-skin="..."] blocks under @layer base), so every page
// follows without its own code. The choice lives in this browser's localStorage (key regence_site_skin) like the other
// appearance settings (pageBackground.ts, boardAppearance.ts) and is applied at startup (main.tsx) and from the settings.
// A new skin is one entry in SITE_SKINS, one block in index.css and its name in the catalogs (settings.siteSkins).

/** The skins, in the order the settings show them; the first is the default. */
// Task 48.21 (owner request 15.12.2026): four more - forest, slate, midnight and high contrast; each passes the contrast
// floor of siteSkin.test.ts (WCAG AA for every text token on every surface, AAA for the high-contrast skin).
export const SITE_SKINS = ['classic', 'calm', 'forest', 'slate', 'midnight', 'contrast'] as const;
export type SiteSkin = (typeof SITE_SKINS)[number];

/** "Classic wood" - the palette the site had before 13.12.2026. */
export const DEFAULT_SITE_SKIN: SiteSkin = SITE_SKINS[0];

const SKIN_KEY = 'regence_site_skin';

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

/** Paints the page with the skin (at startup and on a settings change); persist - also remember the choice. */
export function applySiteSkin(skin: SiteSkin = getSavedSiteSkin(), persist = false): void {
    if (persist) {
        try {
            localStorage.setItem(SKIN_KEY, skin);
        } catch {
            // Storage unavailable - the skin still changes until reload.
        }
    }
    if (typeof document === 'undefined') return;
    document.documentElement.dataset.skin = skin;
}
