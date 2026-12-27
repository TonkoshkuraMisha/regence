// --- FILE: frontend/src/test/resizeObserver.ts ---
// A ResizeObserver for jsdom, which has none, for tests of boards sized by their measured room (hooks/useBoardRoom.ts):
// every observed element reports the width the test sets, at once on observe() and again on each resize. A test that
// installs it restores the old global when it ends.

type Callback = (entries: Array<{ contentRect: { width: number } }>) => void;

/** The installed fake: resize the room, count the observers, take the fake away. */
export interface FakeRoom {
    /** Reports `width` CSS px to every observer, as a resize of the room would (wrap it in act()). */
    resize(width: number): void;
    /** How many observers are connected. */
    connected(): number;
    /** Puts back the ResizeObserver there was before (none in jsdom). */
    restore(): void;
}

/** Installs a ResizeObserver whose every element is `width` CSS px wide. */
export function installResizeObserver(width: number): FakeRoom {
    let current = width;
    const observers = new Set<FakeResizeObserver>();

    class FakeResizeObserver {
        private readonly callback: Callback;

        constructor(callback: Callback) {
            this.callback = callback;
        }

        observe(): void {
            observers.add(this);
            this.report();
        }

        unobserve(): void {
            observers.delete(this);
        }

        disconnect(): void {
            observers.delete(this);
        }

        report(): void {
            this.callback([{contentRect: {width: current}}]);
        }
    }

    const holder = globalThis as { ResizeObserver?: unknown };
    const previous = holder.ResizeObserver;
    holder.ResizeObserver = FakeResizeObserver;
    return {
        resize(next: number) {
            current = next;
            observers.forEach((observer) => observer.report());
        },
        connected: () => observers.size,
        restore() {
            holder.ResizeObserver = previous;
        },
    };
}

/** The device px of a CSS length written in an inline style ("108.803125px") at `ratio`. */
export function devicePxOf(css: string, ratio: number): number {
    return Number.parseFloat(css) * ratio;
}
