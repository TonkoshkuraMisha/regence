// The right/wrong mark (task 49.6, colour blindness): which option gets which verdict, and the mark itself - a tick or a
// cross hidden from screen readers, nothing for an option that is neither.

import {render, screen} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {AnswerMark, VERDICT_GLYPH, verdictOf} from '../AnswerMark';

describe('verdictOf', () => {
    it('nothing before a pick; then the right answer, the wrong pick, and nothing for the rest', () => {
        expect(verdictOf('a', 'a', null)).toBeNull();
        expect(verdictOf('a', 'a', undefined)).toBeNull();
        expect(verdictOf('a', 'a', 'b')).toBe('right');  // the right answer shows even when another was picked
        expect(verdictOf('b', 'a', 'b')).toBe('wrong');
        expect(verdictOf('c', 'a', 'b')).toBeNull();
        expect(verdictOf(0, 0, 0)).toBe('right');        // an index 0 is a pick, not "nothing picked"
    });
});

describe('AnswerMark', () => {
    it('a screen reader hears the verdict in words, as part of the button\'s name', () => {
        render(<button type="button"><AnswerMark verdict="right"/>Catches it</button>);
        // A browser puts a space after the hidden phrase (the sr-only span is absolutely positioned, so not inline);
        // jsdom loads no CSS and joins the two without it.
        expect(screen.getByRole('button', {name: /^Right answer:\s?Catches it$/})).toBeInTheDocument();
    });

    it('a tick or a cross, aria-hidden; nothing for a null verdict', () => {
        const {container, rerender} = render(<AnswerMark verdict="right"/>);
        expect(screen.getByTestId('answer-mark-right')).toHaveTextContent(VERDICT_GLYPH.right);
        expect(screen.getByTestId('answer-mark-right')).toHaveAttribute('aria-hidden', 'true');
        rerender(<AnswerMark verdict="wrong"/>);
        expect(screen.getByTestId('answer-mark-wrong')).toHaveTextContent(VERDICT_GLYPH.wrong);
        rerender(<AnswerMark verdict={null}/>);
        expect(container).toBeEmptyDOMElement();
    });
});
