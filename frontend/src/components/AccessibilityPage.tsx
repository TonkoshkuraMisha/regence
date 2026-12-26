// --- FILE: frontend/src/components/AccessibilityPage.tsx ---
// "Accessibility" (task 49.6): the site's accessibility statement - the aim (WCAG 2.2 level AA, met in part), what works
// (keyboard play, screen readers on the board of a game, blindfold play, contrast of the main text colours, state not by
// colour alone, less motion, two languages), what does not yet (charts, the analysis board, Chess960 castling, the board
// puzzles of the trainers, small coloured text, mouse-only actions) and how to report a barrier ("Report a problem" in the settings menu,
// components/ReportProblem). The text is content/accessibilityStatement.json, in both languages: content of this lazily
// loaded page, not the shared catalogue every page loads first (the first-load budget of task 36.6, as the glossary keeps
// its texts). Each claim describes the code as it is: useBoardKeyboard.ts and useMoveNavigationKeys.ts (keyboard),
// MoveAnnouncer and PositionWords of chessboard/BoardSpeech.tsx on Chessboard.tsx, MoveAnnouncer on GameViewer.tsx and on
// puzzles/PuzzleBoard.tsx (with its squareLabel names; Chess960 reaches it without castling rights: chess960/fen.ts) and
// the spoken verdict of ui/AnswerMark (screen readers), BlindfoldPanel, the skin contrast tests (config/siteSkin.ts: the
// main text tokens), ui/AnswerMark and CoachArrowsOverlay (not by colour alone), the prefers-reduced-motion rule of
// index.css. When one of them changes, change the statement and its review date (reviewed in the JSON). Open without
// sign-in; linked from "About" and "Help". Route is App.tsx.

import {Link} from 'react-router-dom';
import {Accessibility} from 'lucide-react';
import {useI18n} from '../i18n';
import statement from '../content/accessibilityStatement.json';
import type {LocalizedText} from '../content/lessons/format';

/** One item of the statement - something that works or a known gap: its anchor id, a heading and its text. */
interface StatementItem {
    id: string;
    title: LocalizedText;
    body: LocalizedText;
}

export function AccessibilityPage() {
    const {language} = useI18n();
    const say = (text: LocalizedText) => text[language];
    const item = ({id, title, body}: StatementItem) => (
        <li key={id} className="flex flex-col gap-0.5" data-testid={`accessibility-${id}`}>
            <span className="font-bold text-amber-100">{say(title)}</span>
            <span className="text-boxwood/85">{say(body)}</span>
        </li>
    );
    return (
        <article className="max-w-2xl mx-auto w-full px-4 py-6 flex flex-col gap-4" data-testid="accessibility-page">
            <h1 className="text-2xl font-bold text-amber-200 flex items-center gap-2">
                <Accessibility size={22} aria-hidden="true"/> {say(statement.title)}
            </h1>
            <p className="text-boxwood/85">{say(statement.intro)}</p>
            <section className="flex flex-col gap-2">
                <h2 className="text-lg font-bold text-amber-200">{say(statement.worksTitle)}</h2>
                <ul className="flex flex-col gap-2">{statement.works.map(item)}</ul>
            </section>
            <section className="flex flex-col gap-2">
                <h2 className="text-lg font-bold text-amber-200">{say(statement.gapsTitle)}</h2>
                <ul className="flex flex-col gap-2">{statement.gaps.map(item)}</ul>
            </section>
            <section className="flex flex-col gap-1">
                <h2 className="text-lg font-bold text-amber-200">{say(statement.reportTitle)}</h2>
                <p className="text-boxwood/85">{say(statement.reportBody)}</p>
            </section>
            <p className="text-sm text-boxwood/70" data-testid="accessibility-reviewed">{say(statement.reviewed)}</p>
            <nav className="flex flex-wrap gap-4 text-sm">
                <Link to="/help" className="text-amber-400 hover:underline">{say(statement.helpLink)}</Link>
                <Link to="/about" className="text-amber-400 hover:underline">{say(statement.aboutLink)}</Link>
            </nav>
        </article>
    );
}
