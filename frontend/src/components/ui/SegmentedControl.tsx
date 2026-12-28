// --- FILE: frontend/src/components/ui/SegmentedControl.tsx ---
// Tab switcher (shared design components, owner plan of 18.11; docs/ARCHITECTURE.md#regence-shared-design-components): modes and filters on
// one line instead of a scatter of identical buttons. Accessibility - role="tablist"/"tab", aria-selected, left/
// right arrows move the selection (cyclically). Options are caller data: id, label (already in the player's language), icon and
// an optional hint.

import {useRef} from 'react';
import type {KeyboardEvent, ReactNode} from 'react';
import {focusFromPointer} from '../../services/a11y/focusSource';

/** Tab: id - the selection value, label - the label in the player's language. */
export interface SegmentOption<T extends string> {
    id: T;
    label: ReactNode;
    icon?: ReactNode;
    title?: string;
    /** Shows its label also when not selected under iconsUnselected: the label carries news (the chat's unread count). */
    keepLabel?: boolean;
}

interface Props<T extends string> {
    options: SegmentOption<T>[];
    value: T;
    onChange: (id: T) => void;
    /** Group label for screen readers. */
    label: string;
    /** Full width: tabs share the line equally. */
    stretch?: boolean;
    testIdPrefix?: string;
    /**
     * Only the selected tab shows its label; the others show their icon, the label staying their accessible name and
     * tooltip. For a narrow place (the game page's 310 px side column, task 48.41), where three labelled tabs broke
     * onto a second row.
     */
    iconsUnselected?: boolean;
}

/** Row of tabs; a value outside the option list is allowed (then the group is entered from the first tab). */
export function SegmentedControl<T extends string>({options, value, onChange, label, stretch = false, testIdPrefix, iconsUnselected = false}: Props<T>) {
    const refs = useRef<(HTMLButtonElement | null)[]>([]);
    const onKey = (event: KeyboardEvent, index: number) => {
        // Arrows switch tabs only for a keyboard user; after a click they belong to the page (move navigation, focusSource.ts).
        if ((event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') || focusFromPointer()) return;
        event.preventDefault();
        const next = (index + (event.key === 'ArrowRight' ? 1 : options.length - 1)) % options.length;
        onChange(options[next].id);
        refs.current[next]?.focus();
    };
    return (
        <div role="tablist" aria-label={label}
             className={`inline-flex flex-wrap gap-1 rounded-lg bg-black/30 border border-amber-900/50 p-1 ${stretch ? 'w-full' : 'self-start max-w-full'}`}>
            {options.map((option, index) => {
                const selected = option.id === value;
                // The value may come from a neighbouring group (the puzzles page): then the group is entered from the first tab.
                const focusable = selected || (index === 0 && !options.some((o) => o.id === value));
                const iconOnly = iconsUnselected && !selected && !option.keepLabel && option.icon !== undefined;
                // An icon-only tab is named by aria-label, not by hidden text: a tooltip equal to the element's text is a
                // duplicate the layout check refuses (e2e/layout.e2e.ts, title-dup).
                const hiddenLabel = iconOnly && typeof option.label === 'string' ? option.label : undefined;
                const title = option.title ?? hiddenLabel;
                return (
                    <button key={option.id} type="button" role="tab" aria-selected={selected} tabIndex={focusable ? 0 : -1}
                            ref={(el) => {
                                refs.current[index] = el;
                            }}
                            title={title} aria-label={hiddenLabel} onClick={() => onChange(option.id)} onKeyDown={(e) => onKey(e, index)}
                            data-testid={testIdPrefix ? `${testIdPrefix}-${option.id}` : undefined}
                            className={`inline-flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-bold transition-colors cursor-pointer ${
                                stretch ? 'flex-1' : ''} ${selected ? 'bg-amber-700 text-white shadow-sm' : 'text-boxwood/80 hover:text-amber-200 hover:bg-white/5'}`}>
                        {option.icon}{hiddenLabel === undefined ? option.label : null}
                    </button>
                );
            })}
        </div>
    );
}
