// --- FILE: frontend/src/components/xray/lazyXrayOverlay.ts ---
// The X-ray layer of the main board as a chunk of its own (task 48.10). The layer is drawn only while the player has
// X-ray modes on (useXraySettings, saved in the browser), and with the attack maps it computes (services/xray/xrayUtils)
// it was 3.8 KB of the board's first load, which went over its budget (scripts/check-bundle-size.mjs) with task 39.188.
// The board fetches the chunk as soon as any mode is on (preloadXrayOverlay), so it is there by the time a game shows it;
// while it downloads, and if the download fails, there is simply no layer (lazyOptional). The settings panel stays in
// the first load: it is shown with the board and must not appear late.

import {quietFailure} from '../../services/failures';
import {lazyOptional} from '../ui/lazyOptional';

const loadXrayOverlay = () => import('./XrayOverlay');

/** The X-ray layer, loaded on demand: nothing while its chunk downloads or if the download fails. */
export const XrayOverlay = lazyOptional(loadXrayOverlay, (module) => module.XrayOverlay);

/**
 * Fetches the X-ray chunk ahead of its first use. A failure is caught here - the layer asks again when it is shown -
 * though in the built client Vite's preload error still lets staleBundle.ts reload the page once (task 39.176).
 */
export function preloadXrayOverlay(): void {
    loadXrayOverlay().catch(quietFailure('x-ray layer preload'));
}
