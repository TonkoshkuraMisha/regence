// Shared design components (owner plan 18.11): button kinds, a link card and a clickable card (its title the button,
// task 39.183), progress with a role, tabs with keyboard arrows, the page frame and a section's slots beside and right of
// its heading, the mini diagram from either side and on whole device pixels, and the position card with its caption
// (owner request of 24.12); the /design showcase is drawn in both languages.

import {fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {describe, expect, it, vi} from 'vitest';
import {Badge, Button, ButtonLink, buttonClasses, Card, EmptyState, MiniDiagram, Page, PageHeader, PositionCard, ProgressBar, Section, SegmentedControl} from '..';
import {DesignGallery} from '../../DesignGallery';
import {setLanguage} from '../../../i18n';
import {setDevicePixelRatio} from '../../../test/devicePixelRatio';
import {SQUARE_DOT_CLASS, SQUARE_TINT_CLASS} from '../squareMarks';

describe('buttons', () => {
    it('the kind and size give their own classes; a link looks the same', () => {
        expect(buttonClasses('primary', 'lg')).toContain('bg-amber-700');
        expect(buttonClasses('primary', 'lg')).toContain('px-5');
        expect(buttonClasses('danger')).toContain('bg-rose-900/70');
        render(<MemoryRouter><Button variant="primary">A</Button><ButtonLink to="/x" variant="primary">B</ButtonLink></MemoryRouter>);
        expect(screen.getByRole('button', {name: 'A'}).className).toBe(screen.getByRole('link', {name: 'B'}).className);
        expect(screen.getByRole('button', {name: 'A'})).toHaveAttribute('type', 'button');
    });
});

describe('cards', () => {
    it('with to — a link, with onClick — a block whose title is the button, otherwise — a block', () => {
        const onClick = vi.fn();
        render(<MemoryRouter>
            <Card to="/learn" title="link" testId="c1"/>
            <Card onClick={onClick} title="button" description="what it does" testId="c2" badge={<Badge tone="success">ok</Badge>}
                  footer={<span>Open</span>}/>
            <Card title="plain" testId="c3" footer={<span>foot</span>}/>
            <Card to="/workout" title="main" variant="hero" headingLevel={2} testId="c4"/>
        </MemoryRouter>);
        expect(screen.getByTestId('c1').tagName).toBe('A');
        expect(screen.getByTestId('c1')).toHaveAttribute('href', '/learn');
        // A clickable card is a block, and its one button is its title, inside the card's heading: the heading stays in
        // the page's outline, the button is named by the title alone and holds nothing but phrasing content (task 39.183).
        const card = screen.getByTestId('c2');
        expect(card.tagName).toBe('DIV');
        const button = within(card).getByRole('button');
        expect(button).toHaveAccessibleName('button');
        expect(screen.getByRole('heading', {level: 3, name: 'button'})).toContainElement(button);
        expect(button.querySelector('h1, h2, h3, h4, h5, h6, div, p')).toBeNull();
        fireEvent.click(button);
        expect(onClick).toHaveBeenCalledTimes(1);
        expect(card).toHaveTextContent('ok');
        expect(card).toHaveTextContent('what it does');
        expect(screen.getByTestId('c3').tagName).toBe('DIV');
        expect(screen.getByTestId('c3')).toHaveTextContent('foot');
        // A page's main card right under the page title takes a second-level heading; the others keep the third level.
        expect(screen.getByRole('heading', {level: 2, name: 'main'})).toBeInTheDocument();
        expect(screen.getByRole('heading', {level: 3, name: 'plain'})).toBeInTheDocument();
    });

    it('a card compact on a phone hides its icon and keeps three lines of its description there (visual step 19)', () => {
        render(<MemoryRouter>
            <Card to="/programs" title="Programmes" description="Eight-week routes" icon={<span data-testid="icon-compact"/>} compactOnPhone testId="c1"/>
            <Card to="/exam" title="Exam" description="Ten tests" icon={<span data-testid="icon-full"/>} testId="c2"/>
        </MemoryRouter>);
        expect(screen.getByTestId('icon-compact').parentElement).toHaveClass('hidden', 'sm:block');
        expect(screen.getByText('Eight-week routes')).toHaveClass('line-clamp-3', 'sm:line-clamp-none');
        expect(screen.getByTestId('c1')).toHaveClass('p-3', 'sm:p-4');
        // A word longer than the phone's line stays whole there, as the old section cards had it.
        expect(screen.getByRole('heading', {name: 'Programmes'})).toHaveClass('break-normal', 'sm:break-words');
        // A regular card keeps its icon and its whole description at every width.
        expect(screen.getByTestId('icon-full').parentElement).not.toHaveClass('hidden');
        expect(screen.getByText('Ten tests')).not.toHaveClass('line-clamp-3');
        expect(screen.getByTestId('c2')).toHaveClass('p-4');
        expect(screen.getByRole('heading', {name: 'Exam'})).toHaveClass('break-words');
    });
});

describe('mini diagram and position card', () => {
    // The rook stands on a1: bottom left from White's side, top right from Black's.
    const ROOK_A1 = '4k3/8/8/8/8/8/8/R3K3 w - - 0 1';
    const squares = () => Array.from(screen.getByTestId('mini-diagram').children) as HTMLElement[];

    it('turns the board for Black with a light square in the corner; an invalid FEN draws nothing', () => {
        const {rerender} = render(<MiniDiagram fen={ROOK_A1}/>);
        expect(squares()).toHaveLength(64);
        expect(squares()[56].querySelector('img')).not.toBeNull();
        expect(squares()[7].querySelector('img')).toBeNull();
        const light = squares()[0].style.backgroundColor;
        rerender(<MiniDiagram fen={ROOK_A1} orientation="black"/>);
        expect(squares()[7].querySelector('img')).not.toBeNull();
        expect(squares()[56].querySelector('img')).toBeNull();
        expect(squares()[0].style.backgroundColor).toBe(light);
        rerender(<MiniDiagram fen="not a position"/>);
        expect(screen.queryByTestId('mini-diagram')).toBeNull();
    });

    it('declares eight equal rows, so an empty rank is as tall as one with pieces', () => {
        // jsdom lays nothing out: the e2e layout check (diagram-uneven) measures the squares on every page.
        render(<MiniDiagram fen={ROOK_A1}/>);
        expect(screen.getByTestId('mini-diagram')).toHaveClass('grid-cols-8', 'grid-rows-8');
    });

    it("sizes the squares and the frame on whole device pixels of the player's screen", () => {
        // At 125 % a 112 px board would have squares of 17.5 device px, painted unevenly (owner, 24.12.2026): squares of
        // 17 make a 136 device px board (108.8 CSS px and the nudge of ui/boardGeometry.ts), its frame one device pixel.
        setDevicePixelRatio(1.25);
        try {
            render(<MiniDiagram fen={ROOK_A1} size={112}/>);
            const diagram = screen.getByTestId('mini-diagram');
            const devicePx = [diagram.style.width, diagram.style.height, diagram.style.borderWidth]
                .map((css) => Number.parseFloat(css) * 1.25);
            expect(devicePx[0]).toBeCloseTo(136, 2);
            expect(devicePx[1]).toBeCloseTo(136, 2);
            expect(devicePx[2]).toBeCloseTo(1, 2);
            expect(diagram).toHaveClass('box-content');
        } finally {
            setDevicePixelRatio(1);
        }
    });

    it('a position card is one link: the diagram, the title, the task, the badge and the action label', () => {
        render(<MemoryRouter>
            <PositionCard fen={ROOK_A1} orientation="black" title="Rook mate" description="Mate in 12" to="/learn/endgames/kr_edge"
                          action="Start" badge={<Badge tone="success">Completed</Badge>} headingLevel={4} testId="pc"/>
        </MemoryRouter>);
        const card = screen.getByTestId('pc');
        expect(card.tagName).toBe('A');
        expect(card).toHaveAttribute('href', '/learn/endgames/kr_edge');
        expect(within(card).getByRole('heading', {level: 4})).toHaveTextContent('Rook mate');
        expect(within(card).getByTestId('mini-diagram')).toHaveAttribute('data-orientation', 'black');
        expect(within(card).getByTestId('position-card-action')).toHaveTextContent('Start');
        expect(card).toHaveTextContent('Mate in 12');
        expect(card).toHaveTextContent('Completed');
        // No second control inside the link: the action is a label drawn as a button.
        expect(within(card).queryAllByRole('link')).toHaveLength(0);
        expect(within(card).queryAllByRole('button')).toHaveLength(0);
        expect(within(card).queryByTestId('position-card-caption')).toBeNull();
    });

    it('a caption shows on a phone too, unlike the task', () => {
        render(<MemoryRouter>
            <PositionCard fen={ROOK_A1} title="Rook mate" caption="Setup 7 of 20" description="Mate in 12" to="/x" action="Start"/>
        </MemoryRouter>);
        const caption = screen.getByTestId('position-card-caption');
        expect(caption).toHaveTextContent('Setup 7 of 20');
        expect(caption.className).not.toContain('hidden');
        expect(screen.getByText('Mate in 12').className).toContain('hidden sm:block');
    });

    it("draws a trainer's board without kings only when asked, and only a well-formed one", () => {
        // A lone knight: chess.js refuses a position without kings, so a trainer's board says it has none (task 48.31).
        const KNIGHT_E4 = '8/8/8/8/4N3/8/8/8 w - - 0 1';
        const {rerender} = render(<MiniDiagram fen={KNIGHT_E4}/>);
        expect(screen.queryByTestId('mini-diagram')).toBeNull();
        rerender(<MiniDiagram fen={KNIGHT_E4} kingless/>);
        expect(squares()).toHaveLength(64);
        expect(squares()[4 * 8 + 4].querySelector('img')).not.toBeNull();
        expect(squares().filter((square) => square.querySelector('img'))).toHaveLength(1);
        // Still never a broken board: a rank of nine squares, or of seven, draws nothing.
        rerender(<MiniDiagram fen="8/8/8/8/4N4/8/8/8 w - - 0 1" kingless/>);
        expect(screen.queryByTestId('mini-diagram')).toBeNull();
        rerender(<MiniDiagram fen="8/8/8/8/4N2/8/8/8 w - - 0 1" kingless/>);
        expect(screen.queryByTestId('mini-diagram')).toBeNull();
        rerender(<MiniDiagram fen="not a position" kingless/>);
        expect(screen.queryByTestId('mini-diagram')).toBeNull();
    });

    it("marks the exercise's squares where its board marks them, from either side", () => {
        const {rerender} = render(<MiniDiagram fen={ROOK_A1} highlights={['a1']} dots={['d5']} stars={['h8', 'e1']}/>);
        // a1 is bottom left from White's side: the highlight lies on the rook's square.
        expect(squares()[56]).toContainElement(screen.getByTestId('mini-diagram-highlight-a1'));
        expect(squares()[7]).toContainElement(screen.getByTestId('mini-diagram-star-h8'));
        // d5 is the fourth row from the top, the fourth column: a coordinate drill's dot.
        expect(squares()[27]).toContainElement(screen.getByTestId('mini-diagram-dot-d5'));
        // The marks are the drill boards' own (ui/squareMarks.ts), and the piece stands over its square's tint, as there.
        expect(screen.getByTestId('mini-diagram-highlight-a1')).toHaveClass(...SQUARE_TINT_CLASS.split(' '));
        expect(screen.getByTestId('mini-diagram-dot-d5')).toHaveClass(...SQUARE_DOT_CLASS.split(' '));
        const rook = squares()[56].querySelector('img');
        expect(rook).toHaveClass('relative');
        expect(screen.getByTestId('mini-diagram-highlight-a1').compareDocumentPosition(rook!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        // A star beside a piece (the king on e1) is a corner sign, smaller than on an empty square.
        const empty = Number.parseFloat(screen.getByTestId('mini-diagram-star-h8').style.fontSize);
        const beside = Number.parseFloat(screen.getByTestId('mini-diagram-star-e1').style.fontSize);
        expect(beside).toBeLessThan(empty);
        rerender(<MiniDiagram fen={ROOK_A1} orientation="black" highlights={['a1']} dots={['d5']} stars={['h8']}/>);
        expect(squares()[7]).toContainElement(screen.getByTestId('mini-diagram-highlight-a1'));
        expect(squares()[56]).toContainElement(screen.getByTestId('mini-diagram-star-h8'));
        // From Black's side d5 is the fifth row from the top, the fifth column.
        expect(squares()[36]).toContainElement(screen.getByTestId('mini-diagram-dot-d5'));
    });

    it('a card without a position keeps the diagram\'s place: the emblem, or an empty place while it loads', () => {
        const {rerender} = render(<MemoryRouter>
            <PositionCard emblem={<span data-testid="emblem"/>} title="Square colour" to="/train/coord_color" action="Start" testId="pc"/>
        </MemoryRouter>);
        const slot = within(screen.getByTestId('pc')).getByTestId('diagram-slot');
        expect(slot).toContainElement(screen.getByTestId('emblem'));
        expect(within(screen.getByTestId('pc')).queryByTestId('mini-diagram')).toBeNull();
        rerender(<MemoryRouter>
            <PositionCard title="Blindfold" to="/train/blind_move" action="Start" testId="pc"/>
        </MemoryRouter>);
        expect(within(screen.getByTestId('pc')).getByTestId('diagram-slot')).toBeEmptyDOMElement();
    });

    it('the empty place is exactly as large as the diagram that replaces it', () => {
        setDevicePixelRatio(1.25);
        try {
            const {rerender} = render(<MemoryRouter><PositionCard title="t" to="/x" action="a" testId="pc"/></MemoryRouter>);
            const slot = screen.getByTestId('diagram-slot');
            const place = [slot.style.width, slot.style.height, slot.style.borderWidth];
            rerender(<MemoryRouter><PositionCard fen={ROOK_A1} title="t" to="/x" action="a" testId="pc"/></MemoryRouter>);
            const diagram = screen.getByTestId('mini-diagram');
            expect([diagram.style.width, diagram.style.height, diagram.style.borderWidth]).toEqual(place);
            expect(slot).toHaveClass('box-content');
        } finally {
            setDevicePixelRatio(1);
        }
    });
});

describe('section', () => {
    it('a slot beside the heading shares its row; without it the heading stands alone as before', () => {
        const {rerender} = render(<Section title="Basic mates" beside={<span>2 / 6</span>} aside={<span>All</span>}>x</Section>);
        const heading = screen.getByRole('heading', {level: 2, name: 'Basic mates'});
        expect(heading.parentElement).toHaveTextContent(/^Basic mates2 \/ 6$/);
        expect(heading.parentElement?.parentElement).toHaveTextContent('All');
        rerender(<Section title="Basic mates" aside={<span>All</span>}>x</Section>);
        expect(screen.getByRole('heading', {level: 2}).parentElement).toHaveTextContent(/^Basic matesAll$/);
    });
});

describe('indicators and frame', () => {
    it('progress reports the value to screen readers, an empty state — with an action, the page heading — h1', () => {
        render(<MemoryRouter>
            <Page testId="page"><PageHeader title="Title" description="desc" actions={<Button>act</Button>}/></Page>
            <ProgressBar value={3} max={10} label="Progress"/>
            <EmptyState title="Empty" action={<Button>go</Button>}/>
        </MemoryRouter>);
        expect(screen.getByRole('heading', {level: 1})).toHaveTextContent('Title');
        const bar = screen.getByRole('progressbar', {name: 'Progress'});
        expect(bar).toHaveAttribute('aria-valuenow', '3');
        expect(screen.getByText('3 / 10')).toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'go'})).toBeInTheDocument();
    });
});

describe('tabs', () => {
    it('a click and keyboard arrows change the selection', () => {
        const onChange = vi.fn();
        render(<SegmentedControl label="modes" value="a" onChange={onChange} testIdPrefix="t"
                                 options={[{id: 'a', label: 'A'}, {id: 'b', label: 'B'}, {id: 'c', label: 'C'}]}/>);
        expect(screen.getByRole('tablist', {name: 'modes'})).toBeInTheDocument();
        expect(screen.getByTestId('t-a')).toHaveAttribute('aria-selected', 'true');
        fireEvent.click(screen.getByTestId('t-b'));
        expect(onChange).toHaveBeenLastCalledWith('b');
        fireEvent.keyDown(screen.getByTestId('t-a'), {key: 'ArrowLeft'});
        expect(onChange).toHaveBeenLastCalledWith('c');
    });

    it('iconsUnselected: only the selected tab shows its label; the others keep it as their name and tooltip (task 48.41)', () => {
        const icon = <svg aria-hidden/>;
        render(<SegmentedControl label="panel" value="moves" onChange={() => {}} testIdPrefix="t" iconsUnselected
                                 options={[{id: 'moves', label: 'Moves', icon}, {id: 'coach', label: 'Coach', icon},
                                     {id: 'chat', label: 'Chat (3)', icon, keepLabel: true}, {id: 'plain', label: 'Plain'}]}/>);
        expect(screen.getByTestId('t-moves')).toHaveTextContent('Moves');
        // Named by aria-label, with no text of its own: a tooltip equal to the text is a duplicate (layout e2e, title-dup).
        expect(screen.getByTestId('t-coach')).toHaveTextContent(/^$/);
        expect(screen.getByRole('tab', {name: 'Coach'})).toHaveAttribute('title', 'Coach');
        // The unread count is news: a tab asked to keep its label shows it; a tab without an icon has nothing else to show.
        expect(screen.getByTestId('t-chat')).toHaveTextContent('Chat (3)');
        expect(screen.getByTestId('t-plain')).toHaveTextContent('Plain');
        expect(screen.getByText('Plain').tagName).toBe('BUTTON');
    });
});

describe('/design showcase', () => {
    it.each(['uk', 'en'] as const)('is drawn in language %s without keys instead of text', (language) => {
        setLanguage(language, {persist: false});
        render(<MemoryRouter><DesignGallery/></MemoryRouter>);
        const page = screen.getByTestId('design-gallery');
        expect(page.textContent).not.toMatch(/design\.\w+/);
        expect(screen.getAllByRole('progressbar').length).toBeGreaterThan(2);
        setLanguage('en', {persist: false});
    });
});
