// A bot is never taken for a person (house bots in arenas, task 41.36): the robot mark is drawn and named.

import {render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it} from 'vitest';
import {PlayerMarks} from '../PlayerMarks';

describe('the robot mark', () => {
    it('a bot gets a named robot mark even with no other marks', () => {
        render(<MemoryRouter><PlayerMarks bot/></MemoryRouter>);
        expect(screen.getByRole('img', {name: 'Bot'})).toHaveTextContent('🤖');
    });

    it('a person without marks gets nothing', () => {
        const {container} = render(<MemoryRouter><PlayerMarks/></MemoryRouter>);
        expect(container).toBeEmptyDOMElement();
    });
});
