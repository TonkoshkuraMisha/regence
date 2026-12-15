// The feed and posts (task 30.2): the feed, a post with a card, "like", comments, posts in the profile.

import {act, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setToken} from '../../../services/authToken';
import {detectAttachment} from '../../../services/messages';
import {notificationLink} from '../../../services/social';
import type {AppNotification} from '../../../services/social';
import {FeedPage, PostPage, ProfilePosts} from '../FeedPage';
import {notificationText} from '../SocialHeader';
import {formatDate, makeI18n} from '../../../i18n';

type Handler = (url: string, init?: RequestInit) => unknown;

/** The end of a moderator's ban the server sends with writing_banned. */
const BAN_UNTIL = '2026-12-20T10:00:00+00:00';
const banParams = (error: Error) => (error.message === 'writing_banned' ? {until: BAN_UNTIL} : {});

function stubFetch(handler: Handler) {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
        const body = handler(String(url), init);
        const failed = body instanceof Error;
        return {
            ok: !failed, status: failed ? 403 : 200,
            json: async () => (failed ? {detail: {code: body.message, params: banParams(body), message: ''}} : body),
        } as Response;
    });
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

const post = (id: number, extra: Record<string, unknown> = {}) => ({
    id, author: 'magnus', avatar: null, body: `Post ${id}`, attachment: null, created_at: '2026-11-17T10:00:00Z',
    likes: 0, liked: false, comments: 0, mine: false, hidden: false, ...extra,
});

function at(path: string, state?: unknown) {
    return render(
        <MemoryRouter initialEntries={[{pathname: path, state}]}>
            <Routes>
                <Route path="/feed" element={<FeedPage/>}/>
                <Route path="/feed/post/:postId" element={<PostPage/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

beforeEach(() => setToken('jwt'));
afterEach(() => {
    setToken(null);
    vi.unstubAllGlobals();
});

describe('feed', () => {
    it('posts of the people you follow, "like" and a post with a card', async () => {
        const fetchMock = stubFetch((url, init) => {
            if (url.endsWith('/like')) return post(1, {likes: 1, liked: true});
            if (init?.method === 'POST') {
                const sent = JSON.parse(String(init.body));
                return post(9, {author: 'me', mine: true, body: sent.body,
                    attachment: {kind: 'library', ref: '5', white: 'Anderssen', black: 'Kieseritzky', result: '1-0', year: 1851}});
            }
            return {posts: [post(1)], page: 20};
        });
        at('/feed');
        expect(await screen.findByText('Post 1')).toBeInTheDocument();
        await act(async () => fireEvent.click(screen.getByTestId('feed-like')));
        expect(screen.getByTestId('feed-like')).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByTestId('feed-like')).toHaveTextContent('1');

        fireEvent.change(screen.getByTestId('feed-input'), {target: {value: 'Immortal!'}});
        fireEvent.click(screen.getByTestId('feed-attach-toggle'));
        fireEvent.change(screen.getByTestId('feed-attach-ref'), {target: {value: 'https://x.example/library/game/5'}});
        expect(screen.getByTestId('feed-attach-kind')).toHaveValue('library');
        await act(async () => fireEvent.click(screen.getByTestId('feed-publish')));
        const sent = fetchMock.mock.calls.find(([u, i]) => String(u).endsWith('/api/v1/feed') && i?.method === 'POST');
        expect(JSON.parse(String(sent?.[1]?.body))).toEqual({body: 'Immortal!', attachment: {kind: 'library', ref: '5'}, send_anyway: false});
        const cards = await screen.findAllByTestId('feed-post');
        expect(cards[0]).toHaveTextContent('Immortal!');
        expect(cards[0]).toHaveTextContent('Anderssen — Kieseritzky · 1-0 · 1851');
        expect(screen.getByTestId('attachment-library').querySelector('a')).toHaveAttribute('href', '/library/game/5');
    });

    it('"Share" opens a field with a ready achievement; an error — a catalog text', async () => {
        stubFetch((_url, init) => (init?.method === 'POST' ? new Error('writing_banned') : {posts: [], page: 20}));
        at('/feed', {attach: {kind: 'achievement', ref: 'first_game'}});
        expect(await screen.findByTestId('feed-empty')).toBeInTheDocument();
        expect(screen.getByTestId('attachment-achievement')).toHaveTextContent('First game');
        await act(async () => fireEvent.click(screen.getByTestId('feed-publish')));
        expect(await screen.findByRole('alert')).toHaveTextContent(
            `A moderator has suspended your messages and texts for other players until ${formatDate('en', BAN_UNTIL, 'dateTime')}`);
    });

    it('the post page: comments and a new comment', async () => {
        stubFetch((url, init) => {
            if (url.endsWith('/comments') && init?.method === 'POST') {
                return {id: 2, author: 'me', body: 'Thanks', created_at: null, mine: true, can_delete: true};
            }
            return {post: post(4, {comments: 1}), comments: [
                {id: 1, author: 'magnus', body: 'Beautiful', created_at: null, mine: false, can_delete: false}]};
        });
        at('/feed/post/4');
        expect(await screen.findByText('Beautiful')).toBeInTheDocument();
        fireEvent.change(screen.getByTestId('comment-input'), {target: {value: 'Thanks'}});
        await act(async () => fireEvent.click(screen.getByTestId('comment-send')));
        expect(screen.getAllByTestId('post-comment')).toHaveLength(2);
        expect(screen.getByTestId('feed-post')).toHaveTextContent('Comments: 2');
    });

    it('a guest: a request to log in; a player\'s posts in the profile are visible', async () => {
        setToken(null);
        stubFetch(() => ({posts: [post(3)], page: 20}));
        at('/feed');
        expect(screen.getByTestId('feed-login')).toBeInTheDocument();
        // Visual pass, step 11: the request to log in carries the sign-in button, not only a line of text.
        expect(within(screen.getByTestId('feed-login')).getByRole('button', {name: 'Log in'})).toBeInTheDocument();
        render(<MemoryRouter><ProfilePosts username="magnus"/></MemoryRouter>);
        await waitFor(() => expect(screen.getByTestId('profile-posts')).toHaveTextContent('Post 3'));
    });
});

describe('small things', () => {
    it('a link to a library game and a comment notification', () => {
        expect(detectAttachment('/library/game/12')).toEqual({kind: 'library', ref: '12'});
        expect(detectAttachment('/game/12')).toEqual({kind: 'game', ref: '12'});
        // A new game link carries the random public id (task 35.14b).
        expect(detectAttachment('https://regence.club/game/k3vq8mx2rt')).toEqual({kind: 'game', ref: 'k3vq8mx2rt'});
        const n = {id: 1, kind: 'post_comment', payload: {from: 'magnus', post_id: 7}, created_at: null, read: false} as AppNotification;
        expect(notificationLink(n)).toBe('/feed/post/7');
        expect(notificationText(n, makeI18n('en').t)).toBe('New comment from magnus on your post');
    });
});
