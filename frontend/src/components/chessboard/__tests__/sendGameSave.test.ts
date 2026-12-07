// --- FILE: frontend/src/components/chessboard/__tests__/sendGameSave.test.ts ---
// Task 41.41: the save of a counted bot game (tournament, ladder) is repeated while the request is lost or the server busy,
// and stops at the first real answer; which answers are worth repeating.

import {describe, expect, it, vi} from 'vitest';
import {isRetriableSaveStatus, sendGameSave} from '../hooks/useBotGame';

const answer = (status: number) => ({ok: status < 400, status}) as Response;

describe('sendGameSave', () => {
    it('repeats a lost request and a busy server, then returns the first real answer', async () => {
        const send = vi.fn()
            .mockRejectedValueOnce(new TypeError('Failed to fetch'))
            .mockResolvedValueOnce(answer(503))
            .mockResolvedValueOnce(answer(200));
        const sent = await sendGameSave(send, [1, 1, 1]);
        expect(sent.attempts).toBe(3);
        expect(sent.response?.status).toBe(200);
    });

    it('a refusal is final: it is not repeated', async () => {
        const send = vi.fn().mockResolvedValue(answer(409));
        const sent = await sendGameSave(send, [1, 1, 1]);
        expect(send).toHaveBeenCalledOnce();
        expect(sent).toMatchObject({attempts: 1, response: {status: 409}});
    });

    it('gives up after the last pause and says that no answer came', async () => {
        const send = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
        const sent = await sendGameSave(send, [1, 1, 1]);
        expect(send).toHaveBeenCalledTimes(4);
        expect(sent.response).toBeNull();
    });

    it('without pauses sends once (a plain game)', async () => {
        const send = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
        expect((await sendGameSave(send, [])).attempts).toBe(1);
    });

    it('which answers are worth repeating', () => {
        expect([500, 502, 503, 401, 408, 429].every(isRetriableSaveStatus)).toBe(true);
        expect([200, 400, 403, 404, 409, 422].some(isRetriableSaveStatus)).toBe(false);
    });
});
