// --- FILE: frontend/src/components/settings/ThemePreview.tsx ---
// Preview of a theme set (task 18.3): a live position from a game on the set's board, pieces and background.
// Data is a set from config/themePresets.ts (board, pieces, hall background); a simplified board is drawn without game
// logic. Used in Settings.tsx in the list of sets.

import {Chess} from 'chess.js';
import {useMemo} from 'react';
import {BOARD_THEMES, getHarmoniousPieceStyle, getPieceSvgUrl, lastMoveColor} from '../../config/boardAppearance';
import {pageBackgroundStyle} from '../../config/pageBackground';
import type {ThemePreset} from '../../config/themePresets';
import {BoardTextureLayer} from '../chessboard/BoardTextureLayer';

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
    const theme = BOARD_THEMES[preset.board] ?? BOARD_THEMES.walnut;
    const board = useMemo(() => new Chess(PREVIEW_FEN).board(), []);
    return (
        <div className="p-2 rounded-md" style={pageBackgroundStyle(preset.pattern, preset.palette)} data-testid={`preview-${preset.id}`}>
            <div className="relative p-1.5 rounded mx-auto" style={{backgroundColor: theme.border, maxWidth: size + 12}}>
                <BoardTextureLayer theme={theme} where="frame"/>
                <div className="relative grid grid-cols-8 grid-rows-8 aspect-square w-full">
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
    );
}
