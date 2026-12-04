// --- FILE: frontend/src/services/siteStatus.ts ---
// The site's status for every page (task 41.10): the announced maintenance moment (GET /site-status, src/api/site_status.py,
// set by the owner's scripts/site_switches.py). Read by components/MaintenanceBanner.tsx.

import {apiRequest} from './http';

export interface SiteStatus {
    /** ISO time of the announced maintenance, or null. */
    maintenance_at: string | null;
}

export const siteStatusApi = {
    get: () => apiRequest<SiteStatus>('/site-status'),
};
