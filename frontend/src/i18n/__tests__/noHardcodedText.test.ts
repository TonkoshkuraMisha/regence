// --- FILE: frontend/src/i18n/__tests__/noHardcodedText.test.ts ---
// A guard for the rule "all text lives in the catalogs": it parses the sources with the TypeScript tokenizer and fails on any
// Cyrillic in strings, templates and JSX text outside the catalogs. Comments are skipped — they are for developers
// and are written in English. A new interface string written straight into a component will fail this test.

import {readdirSync, readFileSync} from 'node:fs';
import {join, relative, sep} from 'node:path';
import ts from 'typescript';
import {describe, expect, it} from 'vitest';

const SRC = join(__dirname, '..', '..');
const CYRILLIC = /[\u0400-\u04FF]/;

// The message catalogs are the only place for text; tests and test utilities are written in English.
const ALLOWED = [`i18n${sep}messages${sep}`, `${sep}__tests__${sep}`, `test${sep}`];

function sourceFiles(dir: string): string[] {
    return readdirSync(dir, {withFileTypes: true}).flatMap((entry) => {
        const path = join(dir, entry.name);
        if (entry.isDirectory()) return sourceFiles(path);
        return /\.(ts|tsx)$/.test(entry.name) && !entry.name.endsWith('.d.ts') ? [path] : [];
    });
}

const TEXT_TOKENS = new Set([
    ts.SyntaxKind.StringLiteral,
    ts.SyntaxKind.NoSubstitutionTemplateLiteral,
    ts.SyntaxKind.TemplateHead,
    ts.SyntaxKind.TemplateMiddle,
    ts.SyntaxKind.TemplateTail,
    ts.SyntaxKind.JsxText,
]);

/** Strings with Cyrillic in code (not in comments): "file:line: text". */
function hardcodedText(file: string): string[] {
    const text = readFileSync(file, 'utf-8');
    const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true,
        file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
    const found: string[] = [];
    const visit = (node: ts.Node) => {
        if (TEXT_TOKENS.has(node.kind) && CYRILLIC.test(node.getText(source))) {
            const {line} = source.getLineAndCharacterOfPosition(node.getStart(source));
            found.push(`${relative(SRC, file)}:${line + 1}: ${node.getText(source).trim().slice(0, 90)}`);
        }
        ts.forEachChild(node, visit);
    };
    visit(source);
    return found;
}

// Parsing every client file takes a few seconds and grows with the code; on a loaded CI runner it went past the default
// 5 s (a false failure on 01.12.2026), so this scan has its own limit.
const FULL_SCAN_TIMEOUT_MS = 60_000;

describe('interface text — only in the catalogs', () => {
    it('components, hooks, services and configs have no Cyrillic outside comments', {timeout: FULL_SCAN_TIMEOUT_MS}, () => {
        const offenders = sourceFiles(SRC)
            .filter((file) => !ALLOWED.some((allowed) => file.includes(allowed)))
            .flatMap(hardcodedText);
        expect(offenders, `\n${offenders.join('\n')}`).toEqual([]);
    });

    it('the guard really finds text in a string, a template and JSX', () => {
        // The Cyrillic sample is built from code points so that this file itself contains no Cyrillic letters.
        const sample = '\u0442\u0435\u043A\u0441\u0442';
        const probe = join(SRC, 'i18n', '__tests__', 'probe.tsx');
        const source = ts.createSourceFile(probe, [
            `// ${sample} in a comment does not count`,
            `const a = '${sample}';`,
            `const b = \`${sample} \${a}\`;`,
            `const c = <p>${sample}</p>;`,
        ].join('\n'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
        const kinds: ts.SyntaxKind[] = [];
        const visit = (node: ts.Node) => {
            if (TEXT_TOKENS.has(node.kind) && CYRILLIC.test(node.getText(source))) kinds.push(node.kind);
            ts.forEachChild(node, visit);
        };
        visit(source);
        expect(kinds).toEqual([ts.SyntaxKind.StringLiteral, ts.SyntaxKind.TemplateHead, ts.SyntaxKind.JsxText]);
    });
});

// Task 48.20: English written straight into markup escapes the Cyrillic check above. JSX text and the attributes a player
// reads or hears (title, placeholder, aria-label, alt) must come from the catalogs; only these tokens are not text to
// translate - the brand, file formats and units, an HTTP method, and a web address.
const SPOKEN_ATTRIBUTES = new Set(['title', 'placeholder', 'aria-label', 'alt']);
const NOT_TEXT = new Set(['regence', 'PGN', 'FEN', 'px', 'GET']);
const WEB_ADDRESS = /^[\w.-]+\.[a-z]{2,}(\/[\w./-]*)?$/;

/** Whether a piece of markup text needs a catalog key: Latin words that are not one of the tokens above. */
function needsTranslation(text: string): boolean {
    const trimmed = text.trim();
    if (!/[A-Za-z]{2,}/.test(trimmed) || NOT_TEXT.has(trimmed) || WEB_ADDRESS.test(trimmed)) return false;
    return true;
}

/** JSX text and spoken attributes with words outside the catalogs: "file:line: text". */
function markupText(file: string): string[] {
    return markupTextOf(file, readFileSync(file, 'utf-8'));
}

function markupTextOf(file: string, text: string): string[] {
    const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    const found: string[] = [];
    const report = (node: ts.Node, what: string) => {
        const {line} = source.getLineAndCharacterOfPosition(node.getStart(source));
        found.push(`${relative(SRC, file)}:${line + 1}: ${what.slice(0, 90)}`);
    };
    const visit = (node: ts.Node) => {
        if (node.kind === ts.SyntaxKind.JsxText && needsTranslation(node.getText(source))) {
            report(node, node.getText(source).trim());
        }
        if (ts.isJsxAttribute(node) && SPOKEN_ATTRIBUTES.has(node.name.getText(source)) && node.initializer
            && ts.isStringLiteral(node.initializer) && needsTranslation(node.initializer.text)) {
            report(node, node.getText(source));
        }
        ts.forEachChild(node, visit);
    };
    visit(source);
    return found;
}

describe('markup text - only from the catalogs (task 48.20)', () => {
    it('no words in JSX text or in title/placeholder/aria-label/alt outside the catalogs', {timeout: FULL_SCAN_TIMEOUT_MS}, () => {
        const offenders = sourceFiles(SRC)
            .filter((file) => file.endsWith('.tsx') && !ALLOWED.some((allowed) => file.includes(allowed)))
            .flatMap(markupText);
        expect(offenders, `\n${offenders.join('\n')}`).toEqual([]);
    });

    it('the guard finds a word in markup and lets the non-text tokens pass', () => {
        expect(needsTranslation('Play now')).toBe(true);
        expect(needsTranslation('  Resign ')).toBe(true);
        for (const token of ['regence', 'PGN', 'FEN', 'px', 'GET', 'github.com/official-stockfish/Stockfish', '·', '960', '+5']) {
            expect(needsTranslation(token)).toBe(false);
        }
        const probe = join(SRC, 'i18n', '__tests__', 'probe.tsx');
        const found = markupTextOf(probe, 'const a = <p title="Close" className="x">Hello <b>{name}</b> PGN</p>;');
        expect(found).toHaveLength(2);                       // the title and the text; the class and PGN are not text
        expect(markupTextOf(probe, "const b = <p aria-label={t('common.close')}>{t('a.b')}</p>;")).toEqual([]);
    });
});
