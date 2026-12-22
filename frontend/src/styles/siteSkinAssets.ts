// --- FILE: frontend/src/styles/siteSkinAssets.ts ---
// The lazy chunk of the site skins (task 48.21): the token blocks of every skin (siteSkins.css) and the @font-face rules
// of the style skins' heading faces (free fonts, SIL OFL 1.1, ATTRIBUTION.md). config/siteSkin.ts loads it only for a
// skin other than the default and for the settings' previews, so neither weighs on every first load (the budget of
// scripts/check-bundle-size.mjs). Vite evaluates the chunk only after its stylesheet is in the page, so the first render
// that waits for it (main.tsx) never shows the default colours. A @font-face rule fetches nothing by itself: a face's
// file downloads only when a page shows text in it, so a skin still fetches just its own face. Each family here is one
// that a skin names in its --font-serif; siteSkin.test.ts holds the two lists equal.

import './siteSkins.css';
import '@fontsource-variable/playfair-display';
import '@fontsource-variable/jost';
import '@fontsource-variable/nunito';
import '@fontsource-variable/lora';
import '@fontsource-variable/cormorant-garamond';
import '@fontsource-variable/jetbrains-mono';
