// The browser's page translator must not crash React into a blank page (production 06.12.2026: "Failed to execute
// 'insertBefore' on 'Node'" from a phone with automatic translation). The test does what the translator does - every
// text node is replaced with <font><font>translated</font></font> and the original is detached - and then lets React
// update the page. Without the guard the update throws NotFoundError (the first test proves the simulation is real);
// with it the page keeps rendering and the new content appears.

import {act} from 'react';
import {createRoot, type Root} from 'react-dom/client';
import {afterEach, describe, expect, it} from 'vitest';
import {installTranslateGuard} from '../translateGuard';

function Hall({banner, bonus}: {banner: boolean; bonus: boolean}) {
    return (
        <div data-testid="hall">
            {banner && <b>New</b>}Game hall
            <p>{bonus && 'Bonus'}<span>end</span></p>
        </div>
    );
}

/** What Chrome's translator does: each text node is swapped for its own nested <font> elements. */
function translatePage(container: HTMLElement) {
    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
    const texts: Text[] = [];
    while (walker.nextNode()) texts.push(walker.currentNode as Text);
    for (const text of texts) {
        const outer = document.createElement('font');
        const inner = document.createElement('font');
        inner.textContent = `[uk] ${text.data}`;
        outer.appendChild(inner);
        text.parentNode!.replaceChild(outer, text);
    }
}

let container: HTMLDivElement;
let root: Root;

function mount(props: {banner: boolean; bonus: boolean}) {
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    act(() => root.render(<Hall {...props}/>));
}

afterEach(() => {
    try {
        act(() => root.unmount());
    } catch {
        // A crashed root (the first test) may fail to unmount cleanly; the container is dropped anyway.
    }
    container.remove();
});

describe('translateGuard', () => {
    it('without the guard a translated page crashes on the next update (the production bug)', () => {
        mount({banner: false, bonus: false});
        translatePage(container);
        expect(() => act(() => root.render(<Hall banner bonus={false}/>))).toThrow(/not a child|can not be found/);
    });

    it('with the guard the page keeps rendering: new content is shown and removed text is skipped', () => {
        installTranslateGuard();
        installTranslateGuard(); // a second call changes nothing
        mount({banner: false, bonus: true});
        translatePage(container);
        // insertBefore with the detached text as the reference: no crash, the banner is shown (at the end of its parent:
        // where the detached text stood is no longer known).
        act(() => root.render(<Hall banner bonus/>));
        const hall = container.querySelector('[data-testid="hall"]')!;
        expect(hall.querySelector('b')?.textContent).toBe('New');
        expect(hall.textContent).toContain('[uk] Game hall');
        // removeChild of the detached "Bonus" text: skipped instead of throwing; the rest keeps rendering.
        act(() => root.render(<Hall banner bonus={false}/>));
        expect(container.querySelector('span')?.textContent).toBe('[uk] end');
        // Untranslated pages behave as before: a normal update after the guard still works.
        act(() => root.render(<Hall banner={false} bonus={false}/>));
        expect(hall.querySelector('b')).toBeNull();
    });
});
