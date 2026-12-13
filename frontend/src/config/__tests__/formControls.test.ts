// Form controls of the whole site (visual pass, step 2): the page is dark, so native controls (date pickers, number
// spinners, checkboxes, scrollbars) must be drawn dark and in brass everywhere, and every text field shares one style.
// jsdom computes no stylesheet, so the rules are read from index.css itself.
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';

const css = readFileSync(resolve(__dirname, '../../index.css'), 'utf8');

function rule(selector: string): string {
    const start = css.indexOf(`${selector} {`);
    expect(start, selector).toBeGreaterThanOrEqual(0);
    return css.slice(start, css.indexOf('}', start));
}

describe('form controls of the whole site', () => {
    it('the page asks for dark native controls with a brass accent', () => {
        const root = rule(':root');
        expect(root).toContain('color-scheme: dark');
        expect(root).toContain('accent-color: var(--color-amber-600)');
    });

    it('a field reached by the keyboard is outlined', () => {
        expect(rule(':is(input, select, textarea):focus-visible')).toContain('outline: 2px solid');
    });

    it('the shared field style has a visible border and a focus colour', () => {
        expect(rule('.field')).toContain('border: 1px solid');
        expect(rule('.field:focus')).toContain('border-color: var(--color-amber-500)');
    });
});
