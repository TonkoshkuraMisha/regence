// --- FILE: frontend/src/components/About.tsx ---
// "About": third-party work that regence uses, its authors and licences. The piece list is taken
// from the same config as the set choice in the interface, the portraits from the manifest written by
// scripts/download_champions.py, so the page does not diverge from what is actually served. The engine version and
// the link to its source are provided by the server (GET /api/v1/bots/engine); the community link comes from the site settings
// (services/beta.ts, useSiteConfig). Under the title it links to Help (HelpPage.tsx) and to the accessibility statement
// (AccessibilityPage.tsx). Route is App.tsx.

import {useEffect, useState} from 'react';
import {Link} from 'react-router-dom';
import {ArrowLeft, Scale} from 'lucide-react';
import {PIECE_SETS} from '../config/boardAppearance';
import portraitCredits from '../config/portraitCredits.json';
import {CHAMPIONS_LIST, HISTORICAL_BOTS_LIST} from '../config/champions';
import {useI18n} from '../i18n';
import {CommunityLink} from './beta/ReportProblem';
import {useSiteConfig} from '../services/beta';
import {fetchEngineInfo} from '../services/transparency';
import type {EngineInfo} from '../services/transparency';
import type {MessageKey} from '../i18n';
import {quietFailure} from '../services/failures';

interface PortraitCredit {
    file: string;
    license: string;
    license_url: string;
    author: string;
    source_url: string;
}

// Portrait captions (author, licence, source) by the chess player's code.
const PORTRAITS = portraitCredits as Record<string, PortraitCredit>;

/** Chess player's name in the current language (profile getters read the catalog on access). */
function playerName(id: string): string {
    return HISTORICAL_BOTS_LIST.find((bot) => bot.id === id)?.name
        ?? CHAMPIONS_LIST.find((champ) => champ.id === id)?.name
        ?? id;
}

// Libraries the project is built on, with licences; the list is edited by hand together with ATTRIBUTION.md.
/** name is the library's own name; nameKey is a caption with an explanation, which is translated. */
const LIBRARIES: Array<{ name: string; nameKey?: MessageKey; license: string; url: string }> = [
    {name: 'Stockfish', nameKey: 'about.stockfish', license: 'GPL-3.0', url: 'https://github.com/official-stockfish/Stockfish'},
    {name: 'python-chess', license: 'GPL-3.0', url: 'https://github.com/niklasf/python-chess'},
    {name: 'chess.js', license: 'BSD-2-Clause', url: 'https://github.com/jhlywa/chess.js'},
    {name: 'FastAPI', license: 'MIT', url: 'https://github.com/fastapi/fastapi'},
    {name: 'SQLAlchemy', license: 'MIT', url: 'https://github.com/sqlalchemy/sqlalchemy'},
    {name: 'React', license: 'MIT', url: 'https://github.com/facebook/react'},
    {name: 'Tailwind CSS', license: 'MIT', url: 'https://github.com/tailwindlabs/tailwindcss'},
    {name: 'Recharts', license: 'MIT', url: 'https://github.com/recharts/recharts'},
    {name: 'Lucide', nameKey: 'about.lucide', license: 'ISC', url: 'https://github.com/lucide-icons/lucide'},
    {name: 'date-fns', license: 'MIT', url: 'https://github.com/date-fns/date-fns'},
];

// Shared styling classes for sections, headings, links and table cells.
const sectionClass = 'bg-acacia-dark border border-amber-900/40 p-5 rounded shadow-heavy';
const headingClass = 'text-lg font-bold text-amber-200 mb-2';
const linkClass = 'text-amber-400 hover:underline';
const cellClass = 'py-1.5 pr-4 align-top';

/** "About" page: the engine, piece sets, portraits, media, the archive and libraries with licences. */
export default function About() {
    const {t, rich} = useI18n();
    const [engine, setEngine] = useState<EngineInfo | null>(null);
    useEffect(() => {
        fetchEngineInfo()
            .then(setEngine)
            .catch(quietFailure('engine info'));
    }, []);
    const {communityUrl} = useSiteConfig();
    return (
        <div className="w-full max-w-4xl flex flex-col gap-5 text-boxwood-light select-text">
            <div className={`${sectionClass} flex items-center justify-between gap-4`}>
                <div className="flex items-center gap-4">
                    <div
                        className="w-12 h-12 rounded-lg bg-black/40 border-2 border-amber-600/50 flex items-center justify-center text-amber-400 shrink-0">
                        <Scale size={26}/>
                    </div>
                    <div>
                        <h1 className="text-2xl font-bold text-amber-200">{t('about.title')}</h1>
                        <p className="text-sm text-boxwood/75">
                            {t('about.subtitle')}
                        </p>
                        <Link to="/help" className="text-sm text-amber-400 hover:underline" data-testid="about-help-link">
                            {t('about.helpLink')}
                        </Link>
                        <Link to="/accessibility" className="block text-sm text-amber-400 hover:underline" data-testid="about-accessibility-link">
                            {t('about.accessibilityLink')}
                        </Link>
                    </div>
                </div>
                <Link to="/" className={`${linkClass} flex items-center gap-1.5 text-sm shrink-0`}>
                    <ArrowLeft size={15}/> {t('common.backToGame')}
                </Link>
            </div>

            <Link to="/transparency" data-testid="about-transparency"
                  className={`${sectionClass} hover:border-amber-500 transition flex flex-col gap-1`}>
                <span className="font-bold text-amber-200">{t('transparency.title')}</span>
                <span className="text-sm text-boxwood/85">{t('transparency.aboutLink')}</span>
            </Link>

            {communityUrl && (
                <section className={sectionClass} data-testid="about-community">
                    <h2 className={headingClass}>{t('beta.community.title')}</h2>
                    <p className="text-sm leading-relaxed mb-2">{t('beta.community.text')}</p>
                    <CommunityLink className="text-sm"/>
                </section>
            )}

            <section className={sectionClass}>
                <h2 className={headingClass}>{t('about.engineTitle')}</h2>
                <p className="text-sm leading-relaxed">
                    {rich('about.engineText', {
                        link: <a key="link" className={linkClass} href="https://github.com/official-stockfish/Stockfish"
                                 target="_blank" rel="noreferrer">github.com/official-stockfish/Stockfish</a>,
                    })}
                </p>
                {engine?.name && (
                    <p className="text-sm leading-relaxed mt-2" data-testid="engine-version">
                        {rich('about.engineVersion', {
                            name: engine.name,
                            link: <a key="source" className={linkClass} href={engine.source_url}
                                     target="_blank" rel="noreferrer">{t('about.engineSource')}</a>,
                        })}
                    </p>
                )}
            </section>

            <section className={sectionClass}>
                <h2 className={headingClass}>{t('about.piecesTitle')}</h2>
                <table className="data-table w-full text-sm">
                    <thead>
                    <tr className="text-left text-boxwood/65 border-b border-amber-900/40">
                        <th className={cellClass}>{t('about.pieceSet')}</th>
                        <th className={cellClass}>{t('about.author')}</th>
                        <th className={cellClass}>{t('about.license')}</th>
                    </tr>
                    </thead>
                    <tbody>
                    {Object.values(PIECE_SETS).map((set) => (
                        <tr key={set.id} className="border-b border-amber-900/20 last:border-b-0">
                            <td className={cellClass}>{set.shortName}</td>
                            <td className={cellClass}>{set.author}</td>
                            <td className={`${cellClass} font-mono text-xs`}>{set.license}</td>
                        </tr>
                    ))}
                    </tbody>
                </table>
                <p className="text-xs text-boxwood/65 mt-2">
                    {t('about.piecesNote')}
                </p>
            </section>

            <section className={sectionClass}>
                <h2 className={headingClass}>{t('about.portraitsTitle')}</h2>
                <p className="text-xs text-boxwood/65 mb-2">
                    {t('about.portraitsNote')}
                </p>
                {/* On a phone each portrait is a short card (visual pass, step 25; index.css .data-table-stack): the player
                    and the licence on one line, the image's author under them - the licence column no longer runs past
                    the right edge. */}
                <table className="data-table data-table-stack w-full text-sm" data-testid="portrait-credits">
                    <thead>
                    <tr className="text-left text-boxwood/65 border-b border-amber-900/40">
                        <th className={cellClass}>{t('about.chessPlayer')}</th>
                        <th className={cellClass}>{t('about.photographer')}</th>
                        <th className={cellClass}>{t('about.license')}</th>
                    </tr>
                    </thead>
                    <tbody>
                    {Object.entries(PORTRAITS).map(([id, credit]) => (
                        <tr key={id} className="border-b border-amber-900/20 last:border-b-0">
                            <td className={cellClass}>
                                <a className={linkClass} href={credit.source_url} target="_blank" rel="noreferrer">
                                    {playerName(id)}
                                </a>
                            </td>
                            <td className={`${cellClass} wrap-break-word stack-wide max-sm:order-1 max-sm:pt-0 max-sm:text-xs max-sm:text-boxwood/85`} data-label={t('about.photographer')}>
                                {credit.author}
                            </td>
                            <td className={`${cellClass} font-mono text-xs whitespace-nowrap max-sm:text-right`}>
                                {credit.license_url ? (
                                    <a className={linkClass} href={credit.license_url} target="_blank"
                                       rel="noreferrer">{credit.license}</a>
                                ) : credit.license}
                            </td>
                        </tr>
                    ))}
                    </tbody>
                </table>
            </section>

            <section className={sectionClass}>
                <h2 className={headingClass}>{t('about.mediaTitle')}</h2>
                <ul className="text-sm leading-relaxed list-disc pl-5 space-y-1">
                    <li>{t('about.sounds')}</li>
                    <li>{t('about.texture')}</li>
                    <li>{t('about.avatars')}</li>
                </ul>
            </section>

            <section className={sectionClass}>
                <h2 className={headingClass}>{t('about.archiveTitle')}</h2>
                <p className="text-sm leading-relaxed">
                    {t('about.archiveText')}
                </p>
            </section>

            <section className={sectionClass}>
                <h2 className={headingClass}>{t('about.librariesTitle')}</h2>
                <ul className="text-sm grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1">
                    {LIBRARIES.map((lib) => (
                        <li key={lib.name} className="flex justify-between gap-3">
                            <a className={linkClass} href={lib.url} target="_blank" rel="noreferrer">{lib.nameKey ? t(lib.nameKey) : lib.name}</a>
                            <span className="font-mono text-xs text-boxwood/70">{lib.license}</span>
                        </li>
                    ))}
                </ul>
            </section>
        </div>
    );
}
