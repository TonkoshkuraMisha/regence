// --- FILE: frontend/src/services/connectionState.ts ---
// The connection state of the game socket (task 36.7): its values and the name of the local event that carries a change;
// also the local event of a lobby action that waited too long for the connection and was not sent (task 39.71).
// Kept apart from gameSocket.ts so a component can listen to it without the socket module's internals (and tests that
// replace the socket keep working). Raised by services/gameSocket.ts, shown by components/chessboard/ConnectionBadge.tsx.

/** What the player is told about the connection: open, being restored, or the device has no network. */
export type ConnectionState = 'online' | 'reconnecting' | 'offline';

/** The local event carrying a ConnectionState change (never sent by the server). */
export const CONNECTION_STATE_EVENT = 'connection_state';

/** The local event naming a lobby action that waited too long and was not sent: {event, action} (never sent by the server). */
export const ACTION_EXPIRED_EVENT = 'action_expired';
