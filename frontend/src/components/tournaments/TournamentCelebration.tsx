// --- FILE: frontend/src/components/tournaments/TournamentCelebration.tsx ---
// Tournament end screen (owner decision, 17.11; final table - 21.11): after any tournament or arena ends -
// a full-screen window (the backdrop, the rays and the scrolled content are sibling layers - task 41.39).
// For a prize-winner (places 1-3): rays, a large trophy in the place colour (gold, silver, bronze) with a glint,
// a laurel wreath, confetti and fanfare. For the others - a calm place badge without fanfare. Next to the trophy - the player's summary
// (points, wins/draws/losses, rating) and a scrollable table of all participants with avatars, ratings and points;
// the player's row is highlighted and scrolled into view (rows are prepared by services/tournamentResults.ts). Above the table -
// a tournament summary (games, draws, white wins - like the lichess results header), under the name - wins/draws/losses (tournament)
// or performance (arena), at the bottom - "Download CSV" (like results on chess.com). Everything is drawn by code (SVG, canvas, Web Audio) - no third-party images or recordings. Shown once per
// tournament (shouldCelebrate / markCelebrated; the key is the tournament number or a string like "arena-5" for arenas, 33.5); it can be repeated
// by a button. With "reduce motion" - no confetti and no rotation.
// The only storage is localStorage with the key regence_celebrated_<id>. Fanfare - services/soundEngine.ts.
// Used by TournamentsPage.tsx, TournamentGameBar.tsx and arena/ArenaPages.tsx.

import {useEffect, useRef} from 'react';
import {Download, X} from 'lucide-react';
import {useI18n} from '../../i18n';
import {useDialogFocus} from '../ui/useDialogFocus';
import {soundEngine} from '../../services/soundEngine';
import {type ResultRow, type ResultStats, resultsCsv, type TournamentSummary} from '../../services/tournamentResults';
import {PlayerAvatar} from '../PlayerAvatar';
import {MEDALS, Trophy, type Medal} from './Trophy';

// localStorage key prefix: a mark "the celebration for this tournament has already been shown".
const STORAGE_PREFIX = 'regence_celebrated_';
// Confetti duration (ms): volleys from the corners, then rain from above until CONFETTI_MS minus 2.5 s; another 4 s for the rest to fall.
const CONFETTI_MS = 7000;

// Confetti piece colours.
const CONFETTI_COLORS = ['#f6c945', '#e85d5d', '#4fa3e0', '#58c48b', '#b27ae6', '#ffffff', '#ff9f43'];

/** The celebration has not yet been shown for this tournament (storage unavailable - we show it). */
export function shouldCelebrate(tournamentId: number | string): boolean {
    try {
        return localStorage.getItem(`${STORAGE_PREFIX}${tournamentId}`) === null;
    } catch {
        return true;
    }
}

/** Remembers that the celebration for the tournament has been shown. */
export function markCelebrated(tournamentId: number | string): void {
    try {
        localStorage.setItem(`${STORAGE_PREFIX}${tournamentId}`, '1');
    } catch {
        // Storage unavailable - the celebration will show once more, no harm done.
    }
}

/** Whether the system has "reduce motion" enabled (then no confetti and animations). */
function reducedMotion(): boolean {
    return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
        && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

// One confetti piece: position, speed, size, rotation, sway and shape (circle or strip).
interface Piece {
    x: number;
    y: number;
    vx: number;
    vy: number;
    size: number;
    angle: number;
    spin: number;
    color: string;
    round: boolean;
    sway: number;
}

/** Confetti on canvas: two volleys from the bottom corners, then rain from above; gravity, drag, rotation. */
function Confetti() {
    const canvas = useRef<HTMLCanvasElement>(null);
    useEffect(() => {
        const el = canvas.current;
        const ctx = el?.getContext?.('2d');
        if (!el || !ctx || reducedMotion()) return;
        let width = (el.width = window.innerWidth);
        let height = (el.height = window.innerHeight);
        const pieces: Piece[] = [];
        const add = (x: number, y: number, vx: number, vy: number) => pieces.push({
            x, y, vx, vy, size: 6 + Math.random() * 7, angle: Math.random() * Math.PI, spin: (Math.random() - 0.5) * 0.3,
            color: CONFETTI_COLORS[Math.floor(Math.random() * CONFETTI_COLORS.length)], round: Math.random() < 0.25,
            sway: Math.random() * Math.PI * 2,
        });
        const burst = (fromLeft: boolean) => {
            for (let i = 0; i < 90; i++) {
                const speed = 9 + Math.random() * 9;
                const angle = (fromLeft ? -Math.PI / 3 : -2 * Math.PI / 3) + (Math.random() - 0.5) * 0.7;
                add(fromLeft ? 0 : width, height, Math.cos(angle) * speed, Math.sin(angle) * speed * 1.25);
            }
        };
        burst(true);
        burst(false);
        const started = performance.now();
        let rainUntil = started + CONFETTI_MS - 2500;
        let frame = 0;
        const onResize = () => {
            width = el.width = window.innerWidth;
            height = el.height = window.innerHeight;
        };
        window.addEventListener('resize', onResize);
        const tick = (now: number) => {
            if (now < rainUntil && Math.random() < 0.6) add(Math.random() * width, -10, (Math.random() - 0.5) * 2, 2 + Math.random() * 2);
            ctx.clearRect(0, 0, width, height);
            for (const p of pieces) {
                p.vy += 0.18;
                p.vx *= 0.985;
                p.vy *= 0.985;
                p.sway += 0.08;
                p.x += p.vx + Math.sin(p.sway) * 0.8;
                p.y += p.vy;
                p.angle += p.spin;
                ctx.save();
                ctx.translate(p.x, p.y);
                ctx.rotate(p.angle);
                ctx.fillStyle = p.color;
                if (p.round) {
                    ctx.beginPath();
                    ctx.arc(0, 0, p.size / 2.5, 0, Math.PI * 2);
                    ctx.fill();
                } else {
                    ctx.fillRect(-p.size / 2, -p.size / 4, p.size, p.size / 2 * (0.4 + Math.abs(Math.cos(p.sway))));
                }
                ctx.restore();
            }
            for (let i = pieces.length - 1; i >= 0; i--) if (pieces[i].y > height + 40) pieces.splice(i, 1);
            if (now - started < CONFETTI_MS + 4000 && (pieces.length > 0 || now < rainUntil)) frame = requestAnimationFrame(tick);
        };
        frame = requestAnimationFrame(tick);
        return () => {
            rainUntil = 0;
            cancelAnimationFrame(frame);
            window.removeEventListener('resize', onResize);
        };
    }, []);
    return <canvas ref={canvas} className="pointer-events-none fixed inset-0 z-[102]" aria-hidden="true" data-testid="celebration-confetti"/>;
}



// Palette for a place outside the top three: restrained bluish grey, no fanfare or confetti.
const PLAIN: Medal = {
    light: '#e6edf7', main: '#8fa3c0', dark: '#3d4a60', glow: 'rgba(143, 163, 192, 0.35)', ray: 'rgba(160, 180, 210, 0.08)',
    key: 'third',
};

export interface CelebrationProps {
    place: number;
    /** Tournament name in the player's language. */
    title: string;
    size: number;
    onClose: () => void;
    /** Final table of all participants; without it the window shows only the trophy (as before). */
    rows?: ResultRow[];
    /** Player summary above the table. */
    stats?: ResultStats | null;
    /** Whole-tournament summary; an arena has none. */
    summary?: TournamentSummary | null;
    /** Detail caption under the name - "perf." for an arena; for a tournament it is wins/draws/losses. */
    detailLabel?: string;
}

/** Downloads the results table as a CSV file (no server: the file is built in the browser). */
function downloadCsv(rows: ResultRow[], title: string): void {
    try {
        const url = URL.createObjectURL(new Blob(['\ufeff' + resultsCsv(rows)], {type: 'text/csv;charset=utf-8'}));
        const link = document.createElement('a');
        link.href = url;
        link.download = `${title.replace(/[^\p{L}\p{N}]+/gu, '-')}.csv`;
        link.click();
        URL.revokeObjectURL(url);
    } catch {
        // A browser without Blob/URL - the button simply does nothing.
    }
}

/** Place badge outside the top three: a circle with the number instead of a trophy. */
function PlaceBadge({place}: { place: number }) {
    return (
        <div className="flex items-center justify-center w-28 h-28 rounded-full border-4 text-5xl font-black"
             style={{borderColor: PLAIN.main, color: PLAIN.light, background: `radial-gradient(circle, ${PLAIN.dark}, transparent 85%)`,
                 fontFamily: "Georgia, 'Times New Roman', serif"}} data-testid="celebration-badge">
            {place}
        </div>
    );
}

/** Participant table: place, avatar, name, rating, points; scrollable, the player's row is highlighted and visible at once. */
function ResultsTable({rows, summary, title, detailLabel}: {
    rows: ResultRow[]; summary?: TournamentSummary | null; title: string; detailLabel?: string;
}) {
    const {t} = useI18n();
    const mineRef = useRef<HTMLLIElement>(null);
    useEffect(() => {
        mineRef.current?.scrollIntoView?.({block: 'center'});
    }, [rows]);
    return (
        <section className="w-full rounded-xl bg-black/40 border border-amber-200/20 flex flex-col min-h-0" data-testid="celebration-table">
            <h3 className="px-4 py-2 text-sm font-bold uppercase tracking-wide text-amber-200/90 border-b border-amber-200/15">
                {t('celebration.standings')}
            </h3>
            {summary && (
                <p className="px-4 py-1.5 text-xs text-amber-200/80 border-b border-amber-200/10" data-testid="celebration-summary">
                    {t('celebration.summary', {games: summary.games, draws: summary.drawPercent, white: summary.whitePercent})}
                </p>
            )}
            <ol className="overflow-y-auto max-h-[38vh] lg:max-h-[56vh] divide-y divide-amber-200/10">
                {rows.map((r) => (
                    <li key={r.key} ref={r.mine ? mineRef : undefined} data-testid={`celebration-row-${r.key}`} aria-current={r.mine ? 'true' : undefined}
                        className={`flex items-center gap-3 px-4 py-2 text-left ${r.mine ? 'bg-amber-300/20 font-bold' : ''}`}>
                        <span className="w-7 text-right font-mono text-amber-200/80">{r.place}</span>
                        <PlayerAvatar username={r.name} avatar={r.avatar} className="w-8 h-8 rounded-full"/>
                        <span className="flex-1 min-w-0">
                            <span className="block wrap-anywhere text-amber-50">{r.name}</span>
                            {r.detail && (
                                <span className="block text-[12px] font-normal text-amber-200/60" data-testid={`celebration-detail-${r.key}`}>
                                    {detailLabel ? `${detailLabel} ${r.detail}` : r.detail}
                                </span>
                            )}
                        </span>
                        {r.rating !== null && <span className="text-xs text-amber-200/70 font-mono">{r.rating}</span>}
                        <span className="w-12 text-right font-mono text-amber-100">{r.score}</span>
                    </li>
                ))}
            </ol>
            <button type="button" onClick={() => downloadCsv(rows, title)} data-testid="celebration-csv"
                    className="flex items-center justify-center gap-1.5 px-4 py-2 text-sm text-amber-200 border-t border-amber-200/15 hover:bg-amber-200/10 cursor-pointer">
                <Download size={14}/> {t('celebration.downloadCsv')}
            </button>
        </section>
    );
}

/** Player summary: points, wins/draws/losses, rating - as tiles under the place. */
function StatsStrip({stats}: { stats: ResultStats }) {
    const {t} = useI18n();
    const cells = [
        {key: 'points', label: t('celebration.stats.points'), value: stats.points},
        {key: 'record', label: t('celebration.stats.record'), value: `${stats.wins}/${stats.draws}/${stats.losses}`},
        ...(stats.rating !== null ? [{key: 'rating', label: t('celebration.stats.rating'), value: String(stats.rating)}] : []),
    ];
    return (
        <dl className="flex flex-wrap justify-center gap-2" data-testid="celebration-stats">
            {cells.map((c) => (
                <div key={c.key} className="min-w-20 rounded-lg bg-black/35 border border-amber-200/20 px-3 py-1.5">
                    <dt className="text-[12px] uppercase tracking-wide text-amber-200/70">{c.label}</dt>
                    <dd className="text-lg font-bold text-amber-50" data-testid={`celebration-stat-${c.key}`}>{c.value}</dd>
                </div>
            ))}
        </dl>
    );
}

/**
 * Full-screen results screen: for a prize-winner fanfare plays and confetti falls; closed by a button or Escape.
 * Place 1-3 - a trophy in the place colour; below - a badge with the number. With rows a participant table appears next to the trophy.
 */
export function TournamentCelebration({place, title, size, onClose, rows, stats, summary, detailLabel}: CelebrationProps) {
    const {t} = useI18n();
    const podium = place >= 1 && place <= 3;
    const rank = (Math.min(Math.max(place, 1), 3)) as 1 | 2 | 3;
    const medal = podium ? MEDALS[rank] : PLAIN;
    const heading = podium ? t(`celebration.${medal.key}`) : t('celebration.finished');
    const calm = reducedMotion() || !podium;
    const withTable = rows !== undefined && rows.length > 0;
    // Keyboard focus inside the dialog, back to the opener on close (task 48.8).
    const dialog = useRef<HTMLDivElement>(null);
    useDialogFocus(dialog, true);

    useEffect(() => {
        if (podium) soundEngine.playFanfare(rank);
        const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [podium, rank, onClose]);

    return (
        <div ref={dialog} role="dialog" aria-modal="true" aria-label={heading} data-testid="tournament-celebration"
             className="fixed inset-0 z-[100]">
            <style>{`
                @keyframes regence-rays { to { transform: rotate(360deg); } }
                @keyframes regence-pop { 0% { transform: scale(0.2) translateY(60px); opacity: 0; }
                    60% { transform: scale(1.08) translateY(-6px); opacity: 1; } 100% { transform: scale(1) translateY(0); } }
                @keyframes regence-shine { 0%, 35% { transform: translateX(0) skewX(-18deg); }
                    70%, 100% { transform: translateX(420px) skewX(-18deg); } }
                @keyframes regence-leaf { from { transform: scale(0); opacity: 0; } to { transform: scale(1); opacity: 1; } }
                @keyframes regence-title { 0% { transform: translateY(24px); opacity: 0; letter-spacing: 0.5em; }
                    100% { transform: translateY(0); opacity: 1; letter-spacing: 0.06em; } }
                .regence-leaf { transform-box: fill-box; transform-origin: center; animation: regence-leaf 0.45s ease-out both; }
                .regence-shine { animation: regence-shine 3.2s ease-in-out 1s infinite; }
                @media (prefers-reduced-motion: reduce) {
                    .regence-leaf, .regence-shine, .regence-anim { animation: none !important; }
                }
            `}</style>
            {/* The layers are siblings, not nested (bug of 06.12.2026): backdrop-filter makes an element the containing
                block of its fixed descendants, so rays inside the blurred, scrolling window stretched the scrolled area -
                the wheel scrolled the content away into an empty glow, with a light scrollbar beside it. */}
            <div aria-hidden="true" className="absolute inset-0" data-testid="celebration-backdrop"
                 style={{background: `radial-gradient(circle at 50% 40%, ${medal.glow} 0%, transparent 42%), rgba(10, 7, 3, 0.985)`,
                     backdropFilter: 'blur(8px)', WebkitBackdropFilter: 'blur(8px)'}}/>
            {/* Rays: clipped to the screen and never part of the scrolled content */}
            <div aria-hidden="true" className="absolute inset-0 overflow-hidden pointer-events-none">
                <div className="regence-anim absolute left-1/2 top-[42%] w-[160vmax] h-[160vmax] -translate-x-1/2 -translate-y-1/2"
                     data-testid="celebration-rays"
                     style={{
                         background: `repeating-conic-gradient(${medal.ray} 0deg 6deg, transparent 6deg 18deg)`,
                         maskImage: 'radial-gradient(circle, black 0%, transparent 60%)',
                         WebkitMaskImage: 'radial-gradient(circle, black 0%, transparent 60%)',
                         animation: calm ? undefined : 'regence-rays 40s linear infinite',
                     }}/>
            </div>
            {!calm && <Confetti/>}
            {/* Only the content scrolls, and only when it does not fit (a phone); a dark scrollbar, no scrolling of the
                page beneath. */}
            <div className="absolute inset-0 overflow-y-auto overflow-x-hidden overscroll-contain" style={{colorScheme: 'dark'}}
                 data-testid="celebration-scroll">
                <div className={`relative z-[101] min-h-full flex flex-col lg:flex-row items-center justify-center gap-6 lg:gap-12 px-4 py-10 text-center ${withTable ? 'max-w-5xl mx-auto' : ''}`}>
                    <div className="flex flex-col items-center gap-3">
                        <h2 className="regence-anim text-4xl sm:text-6xl font-black uppercase"
                            style={{
                                color: medal.light, textShadow: `0 0 24px ${medal.glow}, 0 4px 0 ${medal.dark}`,
                                fontFamily: "Georgia, 'Times New Roman', serif", animation: calm ? undefined : 'regence-title 0.9s ease-out both',
                            }} data-testid="celebration-title">
                            {heading}
                        </h2>
                        <div className="regence-anim" style={{animation: calm ? undefined : 'regence-pop 0.9s cubic-bezier(.2,1.4,.4,1) 0.15s both'}}>
                            {podium ? <Trophy place={rank}/> : <PlaceBadge place={place}/>}
                        </div>
                        <p className="text-lg sm:text-2xl font-bold text-amber-100" data-testid="celebration-subtitle">{title}</p>
                        <p className="text-base sm:text-lg text-amber-200/90">{t('celebration.place', {place, size})}</p>
                        {stats && <StatsStrip stats={stats}/>}
                        <button type="button" onClick={onClose} autoFocus data-testid="celebration-close"
                                className="mt-2 px-6 py-2.5 rounded-full font-bold text-lg shadow-lg cursor-pointer"
                                style={{background: `linear-gradient(180deg, ${medal.light}, ${medal.main})`, color: medal.dark}}>
                            {t('celebration.continue')}
                        </button>
                    </div>
                    {withTable && <div className="w-full lg:w-[26rem] lg:shrink-0"><ResultsTable rows={rows} summary={summary} title={title} detailLabel={detailLabel}/></div>}
                </div>
            </div>
            <button type="button" onClick={onClose} aria-label={t('celebration.continue')}
                    className="fixed top-3 right-3 z-[103] p-2 rounded-full bg-black/40 text-white hover:bg-black/60">
                <X size={20}/>
            </button>
        </div>
    );
}
