// The trophy SVG (task 39.19): every gradient a leaf points at exists in the same trophy, so the wreath is never
// drawn without its colour (a leaf pointed at #laurel while the gradient was renamed per trophy).

import {render} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {Trophy} from '../Trophy';

describe('Trophy', () => {
    it('the laurel leaves use this trophy\'s own gradient', () => {
        const {container} = render(<Trophy place={1}/>);
        const ids = new Set(Array.from(container.querySelectorAll('[id]'), (el) => el.id));
        const fills = Array.from(container.querySelectorAll('ellipse'), (el) => el.getAttribute('fill') ?? '');
        expect(fills.length).toBeGreaterThan(0);
        for (const fill of fills) {
            const id = /^url\(#(.+)\)$/.exec(fill)?.[1];
            expect(id && ids.has(id)).toBe(true);
        }
    });
});
