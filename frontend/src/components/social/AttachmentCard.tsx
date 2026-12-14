// --- FILE: frontend/src/components/social/AttachmentCard.tsx ---
// Direct message attachment card (task 30.1): a game, a position, a puzzle, a lesson, a tournament. A position and a puzzle are
// a small diagram on the player's board and pieces, the rest is a line with a link.
// Data: an Attachment from services/messages.ts (the feed uses it too); the link is given by attachmentLink, the diagram's
// look is the board theme and piece set from the player's settings (config/boardAppearance.ts, localStorage). Used by
// MessagesPage.tsx and FeedPage.tsx; labels are the dm.* catalog. A game side the server hid (a child the reader may not see,
// task 45.1: the name is null with <side>_hidden) is shown as "Hidden player" (common.hiddenPlayer).

import {useMemo} from 'react';
import {Link} from 'react-router-dom';
import {Chess} from 'chess.js';
import {Award, BookOpen, Crown, Library, Puzzle, Swords, Trophy} from 'lucide-react';
import {useI18n} from '../../i18n';
import type {MessageKey} from '../../i18n';
import {BOARD_THEMES, getPieceSvgUrl, getSavedBoardThemeKey, getSavedPieceSetKey} from '../../config/boardAppearance';
import {lessonById, localized} from '../../content/lessons';
import {attachmentLink} from '../../services/messages';
import type {Attachment, AttachmentKind} from '../../services/messages';
import {buttonClasses} from '../ui/Button';

// Card icon by attachment kind.
const ICONS: Record<AttachmentKind, typeof Swords> = {
    game: Swords, position: Crown, puzzle: Puzzle, lesson: BookOpen, tournament: Trophy, library: Library, achievement: Award,
};

/** Position diagram without interaction; an invalid FEN gives no empty board at all. */
export function MiniDiagram({fen, size = 160}: { fen: string; size?: number }) {
    const board = useMemo(() => {
        try {
            return new Chess(fen).board();
        } catch {
            return null;
        }
    }, [fen]);
    if (!board) return null;
    const theme = BOARD_THEMES[getSavedBoardThemeKey()] ?? BOARD_THEMES.walnut;
    const pieces = getSavedPieceSetKey();
    return (
        <div className="grid grid-cols-8 rounded-sm overflow-hidden border border-black/60" style={{width: size, height: size}}
             data-testid="mini-diagram">
            {board.flatMap((row, r) => row.map((piece, f) => (
                <div key={`${r}${f}`} className="flex items-center justify-center"
                     style={{backgroundColor: (r + f) % 2 === 1 ? theme.dark : theme.light}}>
                    {piece && <img loading="lazy" decoding="async" src={getPieceSvgUrl(pieces, piece.color, piece.type)} alt="" draggable={false} className="w-[88%] h-[88%]"/>}
                </div>
            )))}
        </div>
    );
}

/** Whose turn it is by the FEN: White by default. */
function sideToMove(fen: string): 'w' | 'b' {
    return fen.split(' ')[1] === 'b' ? 'b' : 'w';
}

/** Attachment card: an icon and a description line; for a position and a puzzle, a diagram with a side marker and an "Open" link. */
export function AttachmentCard({attachment}: { attachment: Attachment }) {
    const {t, language} = useI18n();
    const Icon = ICONS[attachment.kind];
    const link = attachmentLink(attachment);
    let line = t(`dm.kinds.${attachment.kind}`);
    const white = attachment.white ?? (attachment.white_hidden ? t('common.hiddenPlayer') : null);
    const black = attachment.black ?? (attachment.black_hidden ? t('common.hiddenPlayer') : null);
    if (attachment.kind === 'game' && white && black) {
        line = `${t('dm.card.game', {white, black})}${attachment.result ? ` · ${attachment.result}` : ''}`;
    } else if (attachment.kind === 'puzzle' && attachment.rating) {
        line = t('dm.card.puzzle', {rating: attachment.rating});
    } else if (attachment.kind === 'tournament' && attachment.size) {
        line = t('dm.card.tournament', {size: attachment.size});
    } else if (attachment.kind === 'library' && (attachment.white || attachment.black)) {
        line = `${t('dm.card.game', {white: attachment.white ?? '?', black: attachment.black ?? '?'})}`
            + `${attachment.result && attachment.result !== '*' ? ` · ${attachment.result}` : ''}${attachment.year ? ` · ${attachment.year}` : ''}`;
    } else if (attachment.kind === 'achievement') {
        line = `${t('dm.kinds.achievement')}: ${t(`achievements.items.${attachment.ref}.name` as MessageKey)}`;
    } else if (attachment.kind === 'lesson') {
        const lesson = lessonById(attachment.ref);
        if (lesson) line = `${t('dm.kinds.lesson')}: ${localized(lesson.title, language)}`;
    }
    const fen = attachment.kind === 'position' ? attachment.ref : attachment.fen;
    return (
        <div className="mt-1 rounded-md border border-amber-900/60 bg-black/30 p-2 flex flex-col gap-1.5 max-w-[260px]"
             data-testid={`attachment-${attachment.kind}`}>
            <span className="flex items-center gap-1.5 text-sm text-amber-100">
                <Icon size={14} className="shrink-0"/>
                <span className="break-words min-w-0">{line}</span>
            </span>
            {fen && (
                <div className="flex items-center gap-2">
                    <MiniDiagram fen={fen}/>
                    <span className={`w-3 h-3 rounded-full border border-black/60 ${sideToMove(fen) === 'w' ? 'bg-stone-100' : 'bg-stone-900'}`}/>
                </div>
            )}
            {link && (
                <Link to={link} className={buttonClasses('primary', 'sm', 'self-start')}>
                    {t('dm.card.open')}
                </Link>
            )}
        </div>
    );
}
