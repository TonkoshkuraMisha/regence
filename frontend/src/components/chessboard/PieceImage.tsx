// --- FILE: frontend/src/components/chessboard/PieceImage.tsx ---
// A piece drawn on a board square (task 48.13, step 37: one image for the play board and the game viewer, which had a copy
// each). The SVG of the chosen set comes from /assets/pieces/{set}/ (getPieceSvgUrl); the style sets the set's scale and a
// shadow matched to the board theme (getHarmoniousPieceStyle, config/boardAppearance.ts). The alt text names the piece in
// the player's language (services/a11y/speech.ts); data-piece ("wn", "bq") is the hook tests and e2e read.

import {getHarmoniousPieceStyle, getPieceSvgUrl} from '../../config/boardAppearance';
import {useI18n} from '../../i18n';
import {pieceName} from '../../services/a11y/speech';
import type {BoardPiece, Translate} from '../../services/a11y/speech';

export interface PieceImageProps {
    piece: { type: string; color: string };
    pieceSet: string;
    boardTheme: string;
    /** A short transform transition (the play board, where pieces are dragged and animated). */
    animated?: boolean;
}

export function PieceImage({piece, pieceSet, boardTheme, animated = false}: PieceImageProps) {
    const {t} = useI18n();
    return (
        <div className="relative w-full h-full pointer-events-none flex items-center justify-center">
            <img loading="eager"
                src={getPieceSvgUrl(pieceSet, piece.color, piece.type)}
                className={animated ? 'object-contain select-none transition-transform duration-75' : 'object-contain select-none'}
                style={getHarmoniousPieceStyle(pieceSet, boardTheme, piece.color)}
                draggable={false}
                alt={pieceName(piece as BoardPiece, t as Translate)} data-piece={`${piece.color}${piece.type}`}
            />
        </div>
    );
}
