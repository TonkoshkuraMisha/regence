// --- FILE: frontend/src/main.tsx ---
// Client entry point: loads styles, sets the site skin and the page background before the first paint, registers phone installation
// and renders the app (App) inside the router.

// First: migrate settings from the old platform name (michess_… → regence_…) before the modules that read settings.
import './migrateStorage'
import { initSentry } from './services/sentry'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
// The interface font (Inter, variable weight; index.css --font-sans) is bundled with the app: no request to a font CDN.
import '@fontsource-variable/inter'
// The logo wordmark font (components/brand/Logo.tsx); only its Latin subset is downloaded.
import './index.css'
import App from './App.tsx'
import { getLanguage, loadCatalog, setLanguage } from './i18n'
import { applyPageBackground } from './config/pageBackground'
import { applySiteSkin } from './config/siteSkin'
import { initPwa } from './services/pwa'
import { installClientErrorReporting } from './services/clientErrors'
import { installTranslateGuard } from './services/translateGuard'
import { installStaleBundleReload, reloadIfStaleChunk } from './services/staleBundle'
import { installReleaseCheck } from './services/releaseCheck'

// The browser's page translator must not crash React into a blank page (translateGuard.ts) - before the first render.
installTranslateGuard()
// A page left open across a release reloads onto it when a lazily loaded part is gone (staleBundle.ts).
installStaleBundleReload()
// A tab kept open across a release (a phone brings it back from memory) takes the new release (releaseCheck.ts).
installReleaseCheck()
// Site colours (skins, config/siteSkin.ts) and the page background (task 18.1) — before the first paint so they do not
// flicker: the first render also waits for a non-default skin's stylesheet (below).
const skinReady = applySiteSkin()
applyPageBackground()
// Sentry (project regence-web) — only when VITE_SENTRY_DSN is set; its library loads in the background (task 36.6).
initSentry()
// Page error reports and the event trail for diagnosing «the page suddenly refreshed» (clientErrors.ts).
installClientErrorReporting()
// Add-to-home-screen installation and the offline page (task 24.2); the service worker only in the production build.
initPwa()

function render() {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </StrictMode>,
  )
}

// The stored language's catalog comes before the first paint (task 36.13: only it is fetched, and English never flashes
// first). A catalog a release removed reloads the page onto the new release once (task 39.176); otherwise, or with that
// reload spent, the page starts in English rather than not at all.
loadCatalog(getLanguage()).then(() => skinReady.then(render), (err: unknown) => {
  if (reloadIfStaleChunk(err)) return
  console.warn('Language catalog did not load, starting in English:', err)
  setLanguage('en', {persist: false})
  void skinReady.then(render)
})