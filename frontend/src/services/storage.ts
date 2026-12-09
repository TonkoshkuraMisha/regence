// Browser storage that never throws (task 45.19, finding E-5 of the second cold pass of 08.12.2026). localStorage and
// sessionStorage throw in some private windows, with site data blocked by the browser and when the quota is full; a read
// at module load (the sound engine, the saved board look) then broke the whole page. Every read and write of a stored
// preference goes through these helpers: an unavailable storage reads as "nothing saved" and a failed write is skipped -
// the preference simply lasts only this visit. The guard test services/__tests__/storageGuard.test.ts refuses a raw
// storage call outside a try block anywhere in src.

export type StorageArea = 'local' | 'session';

/** The browser storage of the area, or null when the browser refuses access to it. */
export function storageArea(area: StorageArea = 'local'): Storage | null {
    try {
        return area === 'local' ? window.localStorage : window.sessionStorage;
    } catch {
        return null;   // access itself is refused (site data blocked): there is no storage this visit
    }
}

/** The stored value of the key; null when nothing is saved or the storage is unavailable. */
export function readStored(key: string, area: StorageArea = 'local'): string | null {
    try {
        return storageArea(area)?.getItem(key) ?? null;
    } catch {
        return null;   // a read refused mid-visit: treated as nothing saved
    }
}

/** Saves the value; false when the storage is unavailable or full (the preference lasts only this visit). */
export function writeStored(key: string, value: string, area: StorageArea = 'local'): boolean {
    try {
        const storage = storageArea(area);
        if (!storage) return false;
        storage.setItem(key, value);
        return true;
    } catch {
        return false;   // quota exceeded or writes refused: the caller keeps the value in memory
    }
}

/** Removes the key; an unavailable storage has nothing to remove. */
export function removeStored(key: string, area: StorageArea = 'local'): void {
    try {
        storageArea(area)?.removeItem(key);
    } catch {
        // storage unavailable: nothing was saved there to remove
    }
}
