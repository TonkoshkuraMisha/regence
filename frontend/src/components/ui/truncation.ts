// A native tooltip only for text that is really cut off (owner remark 01.12.2026: a tooltip repeating the word already on
// screen is a stray box). Truncated text (Tailwind `truncate`) sets its full text as the tooltip on hover, and only when the
// box is narrower than the text; a short name that fits gets none. Used by the header's player name (App.tsx).

/** Sets or removes `title` on `el`: the full text when it does not fit its box, nothing when it does. */
export function titleWhenTruncated(el: HTMLElement, full: string): void {
    if (el.scrollWidth > el.clientWidth) el.title = full;
    else el.removeAttribute('title');
}
