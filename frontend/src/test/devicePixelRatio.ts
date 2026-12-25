// --- FILE: frontend/src/test/devicePixelRatio.ts ---
// Sets the screen's device pixels per CSS pixel in jsdom (window.devicePixelRatio, 1 by default), for tests of code that
// sizes things on whole device pixels (hooks/useDevicePixelRatio.ts, ui/boardGeometry.ts and the boards that use it). A
// test that sets it puts 1 back when it ends.

/** Makes window.devicePixelRatio read `ratio`. */
export function setDevicePixelRatio(ratio: number): void {
    Object.defineProperty(window, 'devicePixelRatio', {configurable: true, value: ratio});
}
