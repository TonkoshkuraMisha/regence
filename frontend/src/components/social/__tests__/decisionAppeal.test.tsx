// Statement of reasons (DSA): the moderation_action notification says what was decided, about what and why, and leads to
// /moderation?appeal=<id>, where the player sends their disagreement.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {makeI18n} from '../../../i18n';
import {ModerationPage} from '../ModerationPage';
import {notificationText} from '../SocialHeader';
import {notificationLink} from '../../../services/social';
import type {AppNotification} from '../../../services/social';
import {setToken} from '../../../services/authToken';

const NOTE = {
    id: 5, kind: 'moderation_action', read: false, created_at: '',
    payload: {report_id: 12, action: 'chat_ban', reason: 'abuse', about: 'player'},
} as AppNotification;

afterEach(() => vi.unstubAllGlobals());

describe('moderation_action', () => {
    it('explains the decision and links to the appeal', () => {
        const {t} = makeI18n('en');
        expect(notificationText(NOTE, t)).toBe(
            'A moderator’s decision about your behaviour: Disable chat for a day. Reason: Abuse. Open it to disagree.');
        expect(notificationText({...NOTE, payload: {...NOTE.payload, reason: 'auto', about: 'post', action: 'hide'}}, t))
            .toContain('caught by the filter');
        expect(notificationLink(NOTE)).toBe('/moderation?appeal=12');
    });

    it('sends the appeal from the moderation page', async () => {
        setToken('jwt');
        const posted: unknown[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            if (init?.method === 'POST') posted.push({url: String(url), body: JSON.parse(String(init.body))});
            const body = String(url).endsWith('/me')
                ? {is_moderator: false, is_cheater: false, open_appeal: false, chat_banned_until: null} : {id: 40};
            return {ok: true, status: 200, json: async () => body} as Response;
        }));
        render(<MemoryRouter initialEntries={['/moderation?appeal=12']}><ModerationPage/></MemoryRouter>);
        fireEvent.change(await screen.findByTestId('decision-appeal-text'), {target: {value: 'I was quoting a game'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('decision-appeal-send'));
        });
        expect(posted).toEqual([{url: expect.stringMatching(/\/moderation\/decision-appeal$/),
            body: {report_id: 12, comment: 'I was quoting a game'}}]);
        expect(screen.getByTestId('decision-appeal-sent')).toBeInTheDocument();
    });
});

describe('the moderator’s explanation and the fair-play mark (task 36.5)', () => {
    it('adds the moderator’s note to the statement of reasons', () => {
        const {t} = makeI18n('en');
        const text = notificationText({...NOTE, payload: {...NOTE.payload, note: 'insults in game 12'}}, t);
        expect(text).toContain('The moderator wrote: “insults in game 12”.');
    });

    it('announces the fair-play mark with its reason and its removal; the link leads to the appeal page', () => {
        const {t} = makeI18n('uk');
        const flagged = {id: 6, kind: 'fair_play_flag', read: false, created_at: '',
            payload: {action: 'mark_cheater', note: 'engine match'}} as AppNotification;
        expect(notificationText(flagged, t)).toContain('«engine match»');
        expect(notificationText({...flagged, payload: {action: 'clear_cheater', note: null}}, t)).toContain('знято');
        expect(notificationLink(flagged)).toBe('/moderation');
    });
});

describe('rating given back (task 46.6)', () => {
    it('tells the victim of a cheater how much came back and links to their own chart', () => {
        const returned = {id: 7, kind: 'rating_returned', read: false, created_at: '',
            payload: {category: 'blitz', points: 14, username: 'anna k'}} as AppNotification;
        expect(notificationText(returned, makeI18n('en').t)).toBe(
            'A past opponent was found to play unfairly: the rating you lost to them is back, +14 (blitz).');
        expect(notificationText(returned, makeI18n('uk').t)).toContain('+14 (бліц)');
        expect(notificationLink(returned)).toBe('/profile/anna%20k');
    });
});
