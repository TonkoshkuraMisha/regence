// Pure rules of the two player bars around the board (task 48.13, step 107; moved out of Chessboard.tsx unchanged):
// which side each bar shows (the top one names an idle side by its colour, the bottom one as the player's own), and what
// a bar of one colour carries - the bot's profile only on the opponent's side, berserk only in a game between people,
// the rating change only of a rated game the server reported, captured pieces only from the standard start, the clock
// only outside correspondence and running only on the side to move. Data comes from the board's own state; the bar
// itself renders (PlayerInfoBar.tsx).
import type {HistoricalBotProfile} from '../../config/champions';
import type {MessageKey} from '../../i18n';
import type {PlayerInfoBarProps} from './PlayerInfoBar';
import type {GamePlayer} from './types';

export type Side = 'white' | 'black';
type BySide<T> = Record<Side, T>;

/** The board's state the bars are built from (one value per colour where it differs by side). */
export interface PlayerBarState {
    boardWidthPx?: number;
    isResizing: boolean;
    myColor: Side;
    botProfile: HistoricalBotProfile | null;
    showGameInfo: boolean;
    players: BySide<GamePlayer>;
    placeOf: (username: string) => number | null;
    isLivePvp: boolean;
    berserk: BySide<boolean>;
    /** The server reported a rating change, and the game is rated. */
    ratingReported: boolean;
    ratingDelta: BySide<number | undefined>;
    showCaptured: boolean;
    captured: BySide<string[]>;
    advantage: BySide<number>;
    clocks: BySide<number>;
    inCorrespondence: boolean;
    clockRunning: boolean;
    turn: Side;
}

/** The bar of one colour, without its idle label (the caller names it by the bar's place). */
export function playerBarProps(side: Side, state: PlayerBarState): Omit<PlayerInfoBarProps, 'idleLabel'> {
    const player = state.players[side];
    return {
        boardWidthPx: state.boardWidthPx,
        isResizing: state.isResizing,
        botProfile: side !== state.myColor ? state.botProfile : null,
        isWhiteSide: side === 'white',
        showGameInfo: state.showGameInfo,
        playerInfo: player,
        arenaPlace: state.placeOf(player.username),
        berserk: state.isLivePvp && state.berserk[side],
        hasRatingInfo: state.ratingReported,
        ratingDelta: state.ratingDelta[side],
        capturedSymbols: state.showCaptured ? state.captured[side] : [],
        advantage: state.advantage[side],
        timeMs: state.clocks[side],
        clock: !state.inCorrespondence,
        running: state.clockRunning && state.turn === side,
    };
}

/** The colours of the top and bottom bar and the i18n keys of their idle labels: the top names its colour, the bottom
 * speaks to the player ("You play White"). */
export function barSides(topIsWhite: boolean): { top: Side; bottom: Side; topIdleKey: MessageKey; bottomIdleKey: MessageKey } {
    return topIsWhite
        ? {top: 'white', bottom: 'black', topIdleKey: 'board.idleWhite', bottomIdleKey: 'board.youBlack'}
        : {top: 'black', bottom: 'white', topIdleKey: 'board.idleBlack', bottomIdleKey: 'board.youWhite'};
}
