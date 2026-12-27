// --- FILE: frontend/src/components/chessboard/NewGameDialog.tsx ---
// "New game" window of the game hall (owner's scheme 18.11): steps "Who with -> Time -> Start" instead of keeping
// all settings in the left column. The window only leads through the steps and remembers the choice; the panels themselves (time control, opponent
// search and friend challenge, bot catalog, workshop, ladder) are passed by the game hall; their rules have not changed.
// The first step has four choices (task 48.24, step 2b, owner decision 16.12.2026): a quick game with a person (matchmaking),
// a game with a friend (the same panel with the invitation open), a bot, and "Tournament now" - a link to the current or
// nearest arena (arena/TournamentNowCard), which needs no time step. A player in a running arena reads above the steps
// that another game pauses it (arena/ArenaPauseNotice, step 3 - allowed, with a warning).
// The "who with" choice is stored in localStorage (regence_new_game_who): on reopening the window goes straight to the "Start" step,
// and a new game starts in two clicks. The game hall closes the window once the game has started.
// Every step fits the window without a scroll (owner's remark of 02.12): the time step is a grid of all controls,
// and the bot step widens the window so the catalog and the chosen master stand side by side.

import {useEffect, useState} from 'react';
import type {ReactNode} from 'react';
import {Bot, Clock, Link2, Swords, Users} from 'lucide-react';
import {useI18n} from '../../i18n';
import {Button, Card, CardGrid, Modal} from '../ui';
import {ArenaPauseNotice, TournamentNowCard} from '../arena/ArenaNow';

/** Who the next game is with: a person found by matchmaking, a friend by invitation, or a bot. */
export type Opponent = 'human' | 'friend' | 'bot';
const OPPONENTS: readonly Opponent[] = ['human', 'friend', 'bot'];
type Step = 'who' | 'time' | 'start';
const STEPS: Step[] = ['who', 'time', 'start'];
const STORAGE_KEY = 'regence_new_game_who';

function savedOpponent(): Opponent | null {
    try {
        const value = localStorage.getItem(STORAGE_KEY);
        return OPPONENTS.find((opponent) => opponent === value) ?? null;
    } catch {
        return null;  // storage unavailable (private mode): the window starts from the first step
    }
}

/** Remembers who the next game is with: the window then opens straight at the "Start" step with that opponent. */
export function rememberOpponent(next: Opponent): void {
    try {
        localStorage.setItem(STORAGE_KEY, next);
    } catch {
        // not remembered: next time the window simply starts from the first step
    }
}

interface Props {
    open: boolean;
    onClose: () => void;
    /** "Time" step: choice of time control. */
    timeControl: ReactNode;
    /** "Start" step with a human: game type, opponent search, challenge a friend. */
    human: ReactNode;
    /** "Start" step with a bot: historical masters, workshop, ladder. */
    bots: ReactNode;
    /** Options of the next game shown at the "Start" step for both opponents (the blindfold level). */
    options?: ReactNode;
    /** The chosen opponent, on every change: the hall opens the invitation panel for a friend. */
    onOpponent?: (opponent: Opponent) => void;
}

export function NewGameDialog({open, onClose, timeControl, human, bots, options, onOpponent}: Props) {
    const {t} = useI18n();
    const [opponent, setOpponent] = useState<Opponent | null>(savedOpponent);
    const [step, setStep] = useState<Step>(opponent ? 'start' : 'who');

    // On every opening the choice is read again: with a remembered opponent, straight to the start, otherwise from the first step.
    useEffect(() => {
        if (!open) return;
        const saved = savedOpponent();
        setOpponent(saved);
        setStep(saved ? 'start' : 'who');
    }, [open]);

    const choose = (next: Opponent) => {
        setOpponent(next);
        rememberOpponent(next);
        setStep('time');
    };

    useEffect(() => {
        if (opponent) onOpponent?.(opponent);
    }, [opponent]); // eslint-disable-line react-hooks/exhaustive-deps -- told once per change of the choice

    const reachable = (target: Step) => target === 'who' || opponent !== null;

    return (
        <Modal open={open} onClose={onClose} size={step === 'start' && opponent === 'bot' ? 'xl' : 'lg'} testId="new-game" icon={<Swords size={20}/>} title={t('newGame.title')}>
            <ArenaPauseNotice/>
            <ol className="grid grid-cols-3 gap-1 text-xs font-bold" data-testid="new-game-steps">
                {STEPS.map((id, index) => (
                    <li key={id}>
                        <button type="button" disabled={!reachable(id)} onClick={() => setStep(id)}
                                aria-current={step === id ? 'step' : undefined} data-testid={`new-game-step-${id}`}
                                className={`w-full rounded-md px-2 py-1.5 border transition-colors cursor-pointer disabled:cursor-default disabled:opacity-40 ${
                                    step === id ? 'bg-amber-700 text-white border-amber-500' : 'bg-black/30 border-amber-900/50 hover:border-amber-600'}`}>
                            {index + 1}. {t(`newGame.steps.${id}`)}
                        </button>
                    </li>
                ))}
            </ol>

            {step === 'who' && (
                <CardGrid cols={2}>
                    <Card onClick={() => choose('human')} testId="new-game-who-human" icon={<Users size={22}/>}
                          variant={opponent === 'human' ? 'hero' : 'default'}
                          title={t('newGame.human')} description={t('newGame.humanText')}/>
                    <Card onClick={() => choose('friend')} testId="new-game-who-friend" icon={<Link2 size={22}/>}
                          variant={opponent === 'friend' ? 'hero' : 'default'}
                          title={t('newGame.friend')} description={t('newGame.friendText')}/>
                    <Card onClick={() => choose('bot')} testId="new-game-who-bot" icon={<Bot size={22}/>}
                          variant={opponent === 'bot' ? 'hero' : 'default'}
                          title={t('newGame.bot')} description={t('newGame.botText')}/>
                    <TournamentNowCard/>
                </CardGrid>
            )}

            {step === 'time' && (
                <div className="flex flex-col gap-3">
                    <p className="text-sm text-boxwood/85 flex items-center gap-1.5"><Clock size={15}/> {t('newGame.timeText')}</p>
                    {timeControl}
                    <Button variant="primary" className="self-end" onClick={() => setStep('start')} data-testid="new-game-next">
                        {t('newGame.next')}
                    </Button>
                </div>
            )}

            {step === 'start' && opponent && (
                <div className="flex flex-col gap-2 min-h-0" data-testid={`new-game-start-${opponent}`}>
                    {options}
                    {opponent === 'bot' ? bots : human}
                </div>
            )}
        </Modal>
    );
}
