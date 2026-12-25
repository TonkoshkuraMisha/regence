// --- FILE: frontend/src/components/ui/Card.tsx ---
// Card (shared design components, owner plan of 18.11; docs/ARCHITECTURE.md#regence-shared-design-components) - one shape for school sections,
// tournaments and puzzle modes: icon, title, short description, status badge, progress and an action at the bottom.
// Variants: default - regular, muted - secondary (closed tournament, "coming soon"), hero - the main one on a page (for
// example, "Grand Course"). With to the whole card is a link. With onClick the card stays a block and its title is the
// button, whose area stretches over the whole card (task 39.183): a button may hold only phrasing content, and one that
// wrapped the card took its heading out of the page's outline and read the whole card as its name. Otherwise just a block
// (then actions go into footer). media - a picture on the left of the text (a position diagram: ui/PositionCard.tsx,
// owner request of 24.12.2026); the title, the description and the footer then stand in one column beside it.
// compactOnPhone - on a phone the card is its title and the first three lines of its description, without the icon, so
// section cards two to a row do not push a page's content screens down (the trainers list, visual step 19); there a title
// word longer than the line runs into the padding whole instead of breaking mid-word ("Diagnostic" in Ukrainian at 360
// px). CardGrid - a card grid: one column on a phone, two on a tablet, three on a wide screen (or two - cols=2).

import type {ReactNode} from 'react';
import {Link} from 'react-router-dom';

// Card variant (see the file header).
export type CardVariant = 'default' | 'muted' | 'hero';

// Background and border per card variant.
const VARIANTS: Record<CardVariant, string> = {
    default: 'bg-acacia/80 border-acacia-light/60',
    muted: 'bg-black/25 border-amber-900/40 opacity-80',
    hero: 'bg-gradient-to-br from-amber-900/60 to-acacia border-amber-500/80',
};
// Hover of a clickable card: border highlight and a slight lift.
const INTERACTIVE_HOVER = 'hover:border-amber-400 hover:-translate-y-px transition';
// Addition for a link card: the hover and a keyboard focus ring around the card.
const INTERACTIVE = `${INTERACTIVE_HOVER} focus-visible:outline-2 focus-visible:outline-amber-300`;
// The title button of a card with onClick. Its ::after covers the card up to the border edge (the card is its positioned
// ancestor), so a click anywhere on the card presses the button and the pointer shows over the whole card. Its own focus
// ring gives way to the card's (STRETCHED_CARD).
const STRETCHED_BUTTON = 'cursor-pointer text-left after:absolute after:-inset-px focus-visible:outline-none';
// A card whose title button is stretched over it: positioned for the button's area, and ringed while the button has the
// keyboard focus - the card's own outline, the very ring a link card draws (the button's ::after drew it a quarter of a
// device pixel further out at the 1.25 scale: a 1px border is drawn one device pixel wide, the -1px inset is 1.25).
const STRETCHED_CARD = 'relative has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-amber-300';

// Card properties; badge, footer and children are optional.
interface CardProps {
    title: ReactNode;
    description?: ReactNode;
    icon?: ReactNode;
    /** Badge in the top right corner (Badge): "completed", "new", "closed". */
    badge?: ReactNode;
    /** Bottom part: progress, buttons. */
    footer?: ReactNode;
    /** A picture on the left (a position diagram); the text column stands beside it. */
    media?: ReactNode;
    /** The title's heading level: 2 for a page's main card right under its title, 4 under a subsection heading. */
    headingLevel?: 2 | 3 | 4;
    variant?: CardVariant;
    /** On a phone: no icon, three lines of the description and a tighter padding (see the file header). */
    compactOnPhone?: boolean;
    to?: string;
    onClick?: () => void;
    testId?: string;
    children?: ReactNode;
}

/** The heading element of each level a card's title may take. */
const HEADINGS = {2: 'h2', 3: 'h3', 4: 'h4'} as const;

/** Card: the root element is chosen by to / onClick (a link, a block with its title as the button, or a block). */
export function Card({title, description, icon, badge, footer, media, headingLevel = 3, variant = 'default', compactOnPhone = false,
                         to, onClick, testId, children}: CardProps) {
    const Heading = HEADINGS[headingLevel];
    const text = (
        <>
            <div className="flex items-start gap-3">
                {icon && (
                    <span className={`shrink-0 rounded-md p-2 ${variant === 'hero' ? 'bg-amber-500/20 text-amber-200' : 'bg-black/25 text-amber-300'} ${compactOnPhone ? 'hidden sm:block' : ''}`}
                          aria-hidden>{icon}</span>
                )}
                <div className="flex flex-col gap-1 min-w-0 flex-1">
                    <div className="flex items-start justify-between gap-2">
                        <Heading className={`font-bold leading-snug min-w-0 ${compactOnPhone ? 'break-normal sm:break-words' : 'break-words'} ${variant === 'hero' ? 'text-lg text-amber-100' : 'text-amber-200'}`}>
                            {onClick ? <button type="button" onClick={onClick} className={STRETCHED_BUTTON}>{title}</button> : title}
                        </Heading>
                        {badge && <span className="shrink-0">{badge}</span>}
                    </div>
                    {description && (
                        <p className={`text-sm text-boxwood/80 leading-snug ${compactOnPhone ? 'line-clamp-3 sm:line-clamp-none' : ''}`}>{description}</p>
                    )}
                </div>
            </div>
            {children}
            {footer && <div className="mt-auto pt-1 flex flex-wrap items-center gap-2">{footer}</div>}
        </>
    );
    const body = media ? (
        <div className="flex gap-3 flex-1 min-w-0">
            <div className="shrink-0">{media}</div>
            <div className="flex flex-col gap-2 min-w-0 flex-1">{text}</div>
        </div>
    ) : text;
    const classes = `rounded-lg border ${compactOnPhone ? 'p-3 sm:p-4' : 'p-4'} flex flex-col gap-3 text-left text-boxwood-light ${VARIANTS[variant]}`;
    if (to) {
        return <Link to={to} data-testid={testId} className={`${classes} ${INTERACTIVE}`}>{body}</Link>;
    }
    if (onClick) {
        return <div data-testid={testId} className={`${classes} ${STRETCHED_CARD} ${INTERACTIVE_HOVER}`}>{body}</div>;
    }
    return <div data-testid={testId} className={classes}>{body}</div>;
}

/** Card grid: 1 / 2 / 3 columns by screen width (cols=2 - at most two). */
export function CardGrid({children, cols = 3}: { children: ReactNode; cols?: 2 | 3 }) {
    return <div className={`grid gap-3 sm:grid-cols-2 ${cols === 3 ? 'lg:grid-cols-3' : ''}`}>{children}</div>;
}
