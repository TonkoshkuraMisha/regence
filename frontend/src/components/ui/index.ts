// --- FILE: frontend/src/components/ui/index.ts ---
// Shared Regence design components (owner plan of 18.11): page frame, cards, buttons, badges, progress,
// tabs, empty state, modal window, a mini diagram and a position card (owner request of 24.12). Usage rules are in docs/ARCHITECTURE.md#regence-shared-design-components; showcase - the /design page.
// A single import point: pages take components with one import from this folder.

export {Page, PageHeader, Section} from './Page';
export type {PageWidth} from './Page';
export {Card, CardGrid} from './Card';
export type {CardVariant} from './Card';
export {MiniDiagram} from './MiniDiagram';
export type {DiagramMarks, DiagramOrientation} from './MiniDiagram';
export {PositionCard, PositionMedia, POSITION_CARD_DIAGRAM_PX, POSITION_CARD_EMBLEM_PX} from './PositionCard';
export {Button, ButtonLink, buttonClasses} from './Button';
export type {ButtonSize, ButtonVariant} from './Button';
export {Badge, EmptyState, ProgressBar} from './Indicators';
export type {BadgeTone} from './Indicators';
export {SegmentedControl} from './SegmentedControl';
export type {SegmentOption} from './SegmentedControl';
export {Modal} from './Modal';
export {Glyph} from './glyphs/Glyph';
export {GLYPH_ART} from './glyphs/glyphArt';
export type {GlyphName} from './glyphs/glyphArt';
