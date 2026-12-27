// The direct challenge from a profile (task 48.13, step 21; task 44.14): a free board first asks the terms (`asking`), creates
// the invitation on "Send" and sends it to the opponent once its code exists, the card shows the terms of that moment, a busy board ignores the intent, and a withdrawn
// invitation - from the card or from the invitation panel, also while the challenge is still on its way - leaves no card.

import {act, renderHook} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {useDirectChallenge, type DirectChallengeOptions} from '../useDirectChallenge';

const TERMS = {baseMs: 180000, incrementMs: 2000, rated: true};

function setup(initial: Partial<DirectChallengeOptions> = {}) {
    let release: () => void = () => undefined;
    const calls = {
        createInvite: vi.fn(), cancelInvite: vi.fn(), takeIntent: vi.fn(), onFailure: vi.fn(),
        send: vi.fn(() => new Promise<void>((resolve) => { release = resolve; })),
    };
    const base: DirectChallengeOptions = {target: null, boardFree: true, inviteCode: null, terms: TERMS, ...calls, ...initial};
    const view = renderHook((props: DirectChallengeOptions) => useDirectChallenge(props), {initialProps: base});
    return {...view, calls, base, delivered: async () => { await act(async () => release()); }};
}

describe('useDirectChallenge', () => {
    it('creates the invitation, sends it once its code exists and shows the card with the terms of that moment', async () => {
        const {result, rerender, calls, base, delivered} = setup();
        rerender({...base, target: 'anna'});
        expect(result.current.asking).toBe('anna');              // the window asks the terms first (44.14)
        expect(calls.createInvite).not.toHaveBeenCalled();
        expect(calls.takeIntent).toHaveBeenCalledTimes(1);
        act(() => result.current.confirmAsk());
        expect(result.current.asking).toBeNull();
        expect(calls.createInvite).toHaveBeenCalledTimes(1);
        expect(calls.send).not.toHaveBeenCalled();

        rerender({...base, target: 'anna', inviteCode: 'C0DE'});
        expect(calls.send).toHaveBeenCalledWith('anna', 'C0DE');
        expect(result.current.sent).toBeNull();                   // not before the server took it
        await delivered();
        expect(result.current.sent).toMatchObject({target: 'anna', code: 'C0DE', ...TERMS});
        expect(typeof result.current.sent?.since).toBe('number');

        rerender({...base, target: 'anna', inviteCode: 'NEW1'});
        expect(calls.send).toHaveBeenCalledTimes(1);              // a later invitation is not sent to her
    });

    it('a board with a game ignores the intent', () => {
        const {rerender, calls, base} = setup({boardFree: false});
        rerender({...base, boardFree: false, target: 'anna'});
        expect(calls.createInvite).not.toHaveBeenCalled();
        expect(calls.takeIntent).not.toHaveBeenCalled();
    });

    it('cancel on the card withdraws exactly the sent invitation', async () => {
        const {result, rerender, calls, base, delivered} = setup();
        rerender({...base, target: 'anna'});
        act(() => result.current.confirmAsk());
        rerender({...base, target: 'anna', inviteCode: 'C0DE'});
        await delivered();
        act(() => result.current.withdrawSent());
        expect(calls.cancelInvite).toHaveBeenCalledWith('C0DE');
        expect(result.current.sent).toBeNull();
    });

    it('an invitation withdrawn while its challenge is on the way brings no card back', async () => {
        const {result, rerender, calls, base, delivered} = setup();
        rerender({...base, target: 'anna'});
        act(() => result.current.confirmAsk());
        rerender({...base, target: 'anna', inviteCode: 'C0DE'});
        act(() => result.current.withdrawInvite());               // "Cancel" in the panel before the server answered
        expect(calls.cancelInvite).toHaveBeenCalledWith();
        await delivered();
        expect(result.current.sent).toBeNull();
    });

    it('a failed send is reported and leaves no card', async () => {
        const failure = new Error('offline');
        const {result, rerender, calls, base} = setup({send: vi.fn(() => Promise.reject(failure))});
        rerender({...base, target: 'anna'});
        act(() => result.current.confirmAsk());
        await act(async () => rerender({...base, target: 'anna', inviteCode: 'C0DE'}));
        expect(calls.onFailure).toHaveBeenCalledWith(failure);
        expect(result.current.sent).toBeNull();
    });

    it('"Cancel" in the window sends nothing, and a later invitation is not sent to her', () => {
        const {result, rerender, calls, base} = setup();
        rerender({...base, target: 'anna'});
        act(() => result.current.dismissAsk());
        expect(result.current.asking).toBeNull();
        rerender({...base, target: 'anna', inviteCode: 'C0DE'});
        expect(calls.createInvite).not.toHaveBeenCalled();
        expect(calls.send).not.toHaveBeenCalled();
    });

    it('a game that begins while the window is open closes it, and a late "Send" creates nothing', () => {
        const {result, rerender, calls, base} = setup();
        rerender({...base, target: 'anna'});
        rerender({...base, target: 'anna', boardFree: false});
        expect(result.current.asking).toBeNull();
        act(() => result.current.confirmAsk());
        expect(calls.createInvite).not.toHaveBeenCalled();
    });
});
