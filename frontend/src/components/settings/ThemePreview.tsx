// --- FILE: frontend/src/components/settings/ThemePreview.tsx ---
// Preview of a theme set (task 18.3): a live position from a game on the set's board, pieces and background.
// Data is a set from config/themePresets.ts (board, pieces, hall background); a simplified board is drawn without game
// logic. Used in Settings.tsx in the list of sets. The squares are whole device pixels (ui/boardGeometry.ts, the room
// measured by hooks/useBoardRoom.ts) and the frame keeps its width around them.

import {Chess} from 'chess.js';
import {useMemo} from 'react';
import {getHarmoniousPieceStyle, getPieceSvgUrl, lastMoveColor, boardThemeOf} from '../../config/boardAppearance';
import {pageBackgroundStyle} from '../../config/pageBackground';
import type {ThemePreset} from '../../config/themePresets';
import {BoardTextureLayer} from '../chessboard/BoardTextureLayer';
import {squareGridIn} from '../ui/boardGeometry';
import {BOARD_ROOM_STYLE, useBoardRoom} from '../../hooks/useBoardRoom';
import {useDevicePixelRatio} from '../../hooks/useDevicePixelRatio';

/** The frame around the preview's squares a side (p-1.5), CSS px. */
const PREVIEW_FRAME_PX = 6;

// Preview position.
// An Italian Game after 4.c3: pieces of all kinds in play, the last move highlighted.
const PREVIEW_FEN = 'r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/2P2N2/PP1P1PPP/RNBQK2R b KQkq - 0 4';
// Squares of the highlighted last move (c2-c3).
const LAST_MOVE = ['c2', 'c3'];

/**
 * Mini-board of the set preset; size is the largest board side in pixels (without the frame). The board shrinks with a
 * narrower card (two cards a row on a phone) and stays square; pieces are sized in percent of a square. An unknown board
 * theme is replaced with walnut.
 */
export function ThemePreview({preset, size = 168}: { preset: ThemePreset; size?: number }) {
    const theme = boardThemeOf(preset.board);
    const board = useMemo(() => new Chess(PREVIEW_FEN).board(), []);
    const devicePixelRatio = useDevicePixelRatio();
    const [roomRef, roomPx] = useBoardRoom();
    const squares = roomPx === null ? null : squareGridIn(roomPx - 2 * PREVIEW_FRAME_PX, devicePixelRatio);
    return (
        <div className="p-2 rounded-md" style={pageBackgroundStyle(preset.pattern, preset.palette)} data-testid={`preview-${preset.id}`}>
            <div ref={roomRef} className="mx-auto" style={{...BOARD_ROOM_STYLE, maxWidth: size + 2 * PREVIEW_FRAME_PX}}>
            <div className="relative rounded mx-auto"
                 style={{backgroundColor: theme.border, padding: PREVIEW_FRAME_PX, width: squares ? squares.outer + 2 * PREVIEW_FRAME_PX : undefined}}>
                <BoardTextureLayer theme={theme} where="frame"/>
                <div className={`relative grid grid-cols-8 grid-rows-8 ${squares ? '' : 'aspect-square w-full'}`}
                     style={squares ? {width: squares.outer, height: squares.outer} : undefined}>
                    {board.flatMap((row, r) => row.map((piece, f) => {
                        const square = `${'abcdefgh'[f]}${8 - r}`;
                        const isDark = (r + f) % 2 === 1;
                        return (
                            <div key={square} className="relative flex items-center justify-center"
                                 style={{backgroundColor: isDark ? theme.dark : theme.light}}>
                                <BoardTextureLayer theme={theme} where="square" isDark={isDark}/>
                                {LAST_MOVE.includes(square) && <div className="absolute inset-0" style={{backgroundColor: lastMoveColor(theme)}}/>}
                                {piece && (
                                    <img loading="lazy" decoding="async" src={getPieceSvgUrl(preset.pieces, piece.color, piece.type)} alt="" draggable={false}
                                         className="relative" style={getHarmoniousPieceStyle(preset.pieces, preset.board, piece.color)}/>
                                )}
                            </div>
                        );
                    }))}
                </div>
            </div>
            </div>
        </div>
    );
}
