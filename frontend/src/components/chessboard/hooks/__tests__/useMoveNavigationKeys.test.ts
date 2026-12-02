// The shared move keys (useMoveNavigationKeys.ts): which key means which step, and when a key belongs to something else
// (typing, a board square in keyboard play, a control that uses arrows itself, shortcuts with modifiers).

import {describe, expect, it} from 'vitest';
import {moveNavigationAction} from '../useMoveNavigationKeys';

function press(key: string, target: HTMLElement = document.body, init: KeyboardEventInit = {}): KeyboardEvent {
    const event = new KeyboardEvent('keydown', {key, bubbles: true, cancelable: true, ...init});
    Object.defineProperty(event, 'target', {value: target});
    return event;
}

function element(html: string): HTMLElement {
    const host = document.createElement('div');
    host.innerHTML = html;
    document.body.appendChild(host);
    return host.firstElementChild as HTMLElement;
}

describe('moveNavigationAction', () => {
    it.each([
        ['ArrowLeft', 'prev'], ['ArrowRight', 'next'], ['ArrowUp', 'first'], ['Home', 'first'],
        ['ArrowDown', 'last'], ['End', 'last'],
    ])('%s steps to %s', (key, action) => {
        expect(moveNavigationAction(press(key))).toBe(action);
    });

    it('other keys are not navigation', () => {
        expect(moveNavigationAction(press('a'))).toBeNull();
        expect(moveNavigationAction(press('Enter'))).toBeNull();
    });

    it('typing in a field, a select or an editable block does not page the game', () => {
        expect(moveNavigationAction(press('ArrowLeft', element('<input>')))).toBeNull();
        expect(moveNavigationAction(press('ArrowRight', element('<textarea></textarea>')))).toBeNull();
        expect(moveNavigationAction(press('ArrowUp', element('<select><option>a</option></select>')))).toBeNull();
        const editable = element('<div contenteditable="true"><span>text</span></div>');
        expect(moveNavigationAction(press('End', editable.querySelector('span') as HTMLElement))).toBeNull();
    });

    it('a board square in keyboard play and controls with their own arrows keep the keys', () => {
        expect(moveNavigationAction(press('ArrowLeft', element('<button data-square="e2"></button>')))).toBeNull();
        expect(moveNavigationAction(press('ArrowRight', element('<button role="radio"></button>')))).toBeNull();
        expect(moveNavigationAction(press('ArrowRight', element('<button role="tab"></button>')))).toBeNull();
    });

    it('a square or a tab focused by a click gives the arrows back to the moves; Tab makes them the control\'s again', () => {
        const square = element('<button data-square="e2"></button>');
        const tab = element('<button role="tab"></button>');
        square.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
        expect(moveNavigationAction(press('ArrowLeft', square))).toBe('prev');
        expect(moveNavigationAction(press('ArrowUp', tab))).toBe('first');
        document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Tab', bubbles: true}));
        expect(moveNavigationAction(press('ArrowLeft', square))).toBeNull();
        expect(moveNavigationAction(press('ArrowUp', tab))).toBeNull();
    });

    it('shortcuts with a modifier are the browser\'s', () => {
        expect(moveNavigationAction(press('ArrowLeft', document.body, {altKey: true}))).toBeNull();
        expect(moveNavigationAction(press('ArrowRight', document.body, {ctrlKey: true}))).toBeNull();
    });
});
