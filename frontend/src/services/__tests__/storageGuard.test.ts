// Browser storage never breaks the page (task 45.19, E-5 of the second cold pass of 08.12.2026). A storage the browser
// refuses (some private windows, blocked site data, a full quota) used to throw from a read at module load - the sound
// engine and the saved board look - and the page did not start. Two checks: the helpers of services/storage.ts treat a
// refused storage as "nothing saved", and a guard walks src with the TypeScript parser and refuses any localStorage or
// sessionStorage use outside a try block (only services/storage.ts touches them directly, inside try).

import {readFileSync, readdirSync, statSync} from 'node:fs';
import {join} from 'node:path';
import ts from 'typescript';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {readStored, removeStored, storageArea, writeStored} from '../storage';
import {getSavedBoardThemeKey, getSavedPieceSetKey, DEFAULT_PIECE_SET} from '../../config/boardAppearance';

const SRC = join(__dirname, '..', '..');

function sources(dir: string, out: string[] = []): string[] {
    for (const name of readdirSync(dir)) {
        const path = join(dir, name);
        if (statSync(path).isDirectory()) {
            if (name !== '__tests__' && name !== 'test') sources(path, out);
        } else if (/\.(ts|tsx)$/.test(name) && !/\.test\./.test(name)) {
            out.push(path);
        }
    }
    return out;
}

/** "file:line" of every localStorage / sessionStorage identifier that is not inside the block of a try statement. */
function unguardedStorageUses(): string[] {
    const found: string[] = [];
    for (const file of sources(SRC)) {
        const text = readFileSync(file, 'utf8');
        const kind = file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
        const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, kind);
        const visit = (node: ts.Node): void => {
            if (ts.isIdentifier(node) && (node.text === 'localStorage' || node.text === 'sessionStorage')) {
                let guarded = false;
                for (let at: ts.Node = node; at.parent; at = at.parent) {
                    if (ts.isTryStatement(at.parent) && at.parent.tryBlock === at) {
                        guarded = true;
                        break;
                    }
                }
                if (!guarded) found.push(`${file}:${source.getLineAndCharacterOfPosition(node.getStart()).line + 1}`);
            }
            ts.forEachChild(node, visit);
        };
        visit(source);
    }
    return found;
}

// Reading and parsing every client file grows with the code; on a loaded CI runner under coverage it went past the
// default 5 s (a false failure on train 141, 21.12.2026, 617 ms alone locally), so this scan has its own limit, as the
// full scans of noHardcodedText.test.ts do.
const FULL_SCAN_TIMEOUT_MS = 60_000;

describe('browser storage', () => {
    afterEach(() => vi.restoreAllMocks());

    it('no localStorage or sessionStorage use outside a try block anywhere in src', {timeout: FULL_SCAN_TIMEOUT_MS}, () => {
        expect(unguardedStorageUses()).toEqual([]);
    });

    it('a refused storage reads as nothing saved, and writes are skipped without an exception', () => {
        vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
            throw new DOMException('The operation is insecure.', 'SecurityError');
        });
        vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
            throw new DOMException('Quota exceeded', 'QuotaExceededError');
        });
        vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
            throw new DOMException('The operation is insecure.', 'SecurityError');
        });
        expect(readStored('regence_board_theme')).toBeNull();
        expect(writeStored('regence_board_theme', 'walnut')).toBe(false);
        expect(() => removeStored('regence_board_theme')).not.toThrow();
        expect(getSavedBoardThemeKey()).toBe('walnut');
        expect(getSavedPieceSetKey()).toBe(DEFAULT_PIECE_SET);
    });

    it('an available storage keeps the value', () => {
        expect(storageArea('session')).not.toBeNull();
        expect(writeStored('regence_probe', '1', 'session')).toBe(true);
        expect(readStored('regence_probe', 'session')).toBe('1');
        removeStored('regence_probe', 'session');
        expect(readStored('regence_probe', 'session')).toBeNull();
    });
});
