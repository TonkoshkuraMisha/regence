// --- FILE: frontend/src/services/translateGuard.ts ---
// Keeps the page alive when the browser's page translator (Chrome / Google Translate) rewrites the text.
//
// The translator replaces each text node it translates with its own <font> wrappers and detaches the original node.
// React still holds the original node, so its next update calls insertBefore / removeChild with a node that is no
// longer a child of the parent, the browser throws NotFoundError and the whole app unmounts - a blank page. Production
// 06.12.2026: three such crashes in a row from a phone with automatic translation into Ukrainian
// ("Failed to execute 'insertBefore' on 'Node'", client_error in the API log).
//
// The guard patches the two DOM methods once, before React renders (main.tsx):
// - insertBefore with a reference node that is not a child: insert before the child of this parent that still holds the
//   reference node, or append when the reference node is detached altogether (the translator's usual case - where it
//   stood is no longer known, so the new content shows at the end of its parent instead of crashing the page);
// - removeChild of a node that is not a child: nothing to remove, the call is skipped.
// Normal calls go to the original methods unchanged. A translated page may show a stale fragment of text until the
// next full render, which is far better than a blank page. Our own Ukrainian catalog (the EN / UA switch) needs no
// translator at all.

let installed = false;

/** The child of parent that contains node (node itself or the translator's wrapper around it), or null if none. */
function childHolding(parent: Node, node: Node): Node | null {
    let current: Node | null = node;
    while (current && current.parentNode !== parent) {
        current = current.parentNode;
    }
    return current;
}

/** Installs the guard on Node.prototype; safe to call more than once. */
export function installTranslateGuard(): void {
    if (installed || typeof Node !== 'function' || !Node.prototype) return;
    installed = true;
    const originalInsertBefore = Node.prototype.insertBefore;
    const originalRemoveChild = Node.prototype.removeChild;

    Node.prototype.insertBefore = function insertBefore<T extends Node>(this: Node, node: T, child: Node | null): T {
        if (child && child.parentNode !== this) {
            return originalInsertBefore.call(this, node, childHolding(this, child)) as T;
        }
        return originalInsertBefore.call(this, node, child) as T;
    };

    Node.prototype.removeChild = function removeChild<T extends Node>(this: Node, child: T): T {
        if (child.parentNode !== this) return child;
        return originalRemoveChild.call(this, child) as T;
    };
}
