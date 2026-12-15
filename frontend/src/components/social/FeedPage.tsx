// --- FILE: frontend/src/components/social/FeedPage.tsx ---
// Feed and posts (task 30.2): /feed is the post field and the subscription feed; /feed/post/:postId is a post with
// comments; ProfilePosts is the player's posts in the profile. Sharing from another page:
// navigate('/feed', {state: {attach: {kind, ref}}}): the post field opens with a ready card.
// Data: services/feed.ts, feedApi (GET /api/v1/feed is the subscription feed, /feed/user/{name}, /feed/posts/{id}, publishing,
// like, comments; src/api/feed.py). A post text is up to 2000 characters, a comment up to 500 (like BODY_MAX and COMMENT_MAX
// in src/services/feed.py); the feed page loads 20 posts at a time with a "more" load. The insult filter and held
// texts are in Civility.tsx. Routes are App.tsx; ProfilePosts is rendered by Profile.tsx.
// Someone else's post or comment carries the report flag and the block icon (BlockButton.tsx, task 46.8).

import {useCallback, useEffect, useState} from 'react';
import type {FormEvent} from 'react';
import {Link, useLocation, useNavigate, useParams} from 'react-router-dom';
import {PlayerMarks} from '../PlayerMarks';
import {ArrowLeft, Heart, MessageCircle, Newspaper, Paperclip, Send, Trash2} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {feedApi} from '../../services/feed';
import {useReleaseHold} from '../../services/releaseCheck';
import type {Post, PostComment} from '../../services/feed';
import {AttachmentCard} from './AttachmentCard';
import {AttachmentPicker} from './AttachmentPicker';
import type {AttachmentDraft} from './AttachmentPicker';
import {FlaggedNotice, HeldNote, isTextFlagged, RulesLink, TextReportButton} from './Civility';
import {BlockButton} from './BlockButton';
import {FEED_COMMENT_MAX, FEED_POST_MAX} from '../../config/textLimits';
import {showFailure} from '../../services/failures';
import {confirmAction} from '../../services/confirm';
import {LoadFailed, loadFailure, useRetry} from '../ui/LoadFailed';
import {buttonClasses} from '../ui/Button';
import {PageHeader} from '../ui/Page';
import {GuestNotice} from '../GuestNotice';


/** New post field with an attachment; on a filter refusal it shows FlaggedNotice and lets one send it for review. */
export function Composer({initial, onPosted}: { initial: AttachmentDraft | null; onPosted: (post: Post) => void }) {
    const {t} = useI18n();
    const [body, setBody] = useState('');
    const [draft, setDraft] = useState<AttachmentDraft | null>(initial);
    const [attachOpen, setAttachOpen] = useState(Boolean(initial));
    const [sending, setSending] = useState(false);
    const [error, setError] = useState<UiMessage | null>(null);
    // A typed post is not lost to a new release's reload (task 45.9).
    useReleaseHold(body.trim() !== '' || draft !== null);
    const [flagged, setFlagged] = useState(false);

    const submit = (e?: FormEvent, sendAnyway = false) => {
        e?.preventDefault();
        const attachment = draft && draft.ref.trim() ? {kind: draft.kind, ref: draft.ref.trim()} : null;
        if (sending || (!body.trim() && !attachment)) return;
        setSending(true);
        setFlagged(false);
        feedApi.create(body, attachment, sendAnyway).then((post) => {
            setBody('');
            setDraft(null);
            setAttachOpen(false);
            setError(null);
            onPosted(post);
        }).catch((err) => {
            if (isTextFlagged(err)) setFlagged(true);
            else setError(errorMessage(err, 'common.networkError'));
        }).finally(() => setSending(false));
    };

    return (
        <form onSubmit={(e) => submit(e)} className="flex flex-col gap-2 bg-black/20 rounded-md p-2 border border-amber-900/40" data-testid="feed-composer">
            {flagged && <FlaggedNotice onRephrase={() => setFlagged(false)} onSendAnyway={() => submit(undefined, true)}/>}
            <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={3} maxLength={FEED_POST_MAX} placeholder={t('feed.placeholder')}
                      data-testid="feed-input" className="field w-full px-2 py-1 text-sm resize-y"/>
            {attachOpen && <AttachmentPicker draft={draft} onChange={setDraft} testId="feed" onRemove={() => {
                setDraft(null);
                setAttachOpen(false);
            }}/>}
            {draft?.kind === 'achievement' && draft.ref && <AttachmentCard attachment={{kind: 'achievement', ref: draft.ref}}/>}
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            <div className="flex items-center justify-between gap-2">
                <button type="button" onClick={() => setAttachOpen((v) => !v)} data-testid="feed-attach-toggle"
                        className="flex items-center gap-1 text-sm text-boxwood/80 hover:text-amber-300">
                    <Paperclip size={15}/> {t('dm.attach')}
                </button>
                <button type="submit" disabled={sending} data-testid="feed-publish"
                        className={buttonClasses('primary', 'md', 'flex gap-1')}>
                    <Send size={14}/> {t('feed.publish')}
                </button>
            </div>
        </form>
    );
}

/** Post: author, text, attachment, like, comments, a report (someone else's) or deletion (one's own); linkToPost is a link to the post page. */
export function PostCard({post, onChange, onRemoved, linkToPost = true}: {
    post: Post;
    onChange: (post: Post) => void;
    onRemoved: (id: number) => void;
    linkToPost?: boolean;
}) {
    const {t, date} = useI18n();
    const loggedIn = Boolean(getToken());
    const remove = async () => {
        if (!(await confirmAction(t('feed.deleteConfirm')))) return;
        feedApi.remove(post.id).then(() => onRemoved(post.id)).catch(showFailure());
    };
    return (
        <article className="bg-black/25 border border-amber-900/40 rounded-md p-3 flex flex-col gap-1.5" data-testid="feed-post">
            <header className="flex items-center justify-between gap-2 text-sm">
                {post.author ? (
                    <span className="flex items-center gap-1 min-w-0">
                        <Link to={`/profile/${encodeURIComponent(post.author)}`} className="font-bold hover:underline min-w-0 wrap-anywhere">{post.author}</Link>
                        <PlayerMarks sponsor={post.sponsor} podium={post.podium}/>
                    </span>
                ) : <span/>}
                <span className="text-xs text-boxwood/60 shrink-0">{post.created_at ? date(post.created_at, 'short') : ''}</span>
            </header>
            {post.hidden && <p className="text-xs text-rose-300" data-testid="feed-hidden">{t('feed.hidden')}</p>}
            {post.held && <HeldNote/>}
            {post.body && <p className="whitespace-pre-wrap break-words text-sm">{post.body}</p>}
            {post.attachment && <AttachmentCard attachment={post.attachment}/>}
            <footer className="flex items-center gap-4 text-sm text-boxwood/80 mt-1">
                <button type="button" disabled={!loggedIn} aria-pressed={post.liked} aria-label={t('feed.like')} title={t('feed.like')}
                        data-testid="feed-like" onClick={() => feedApi.like(post.id, !post.liked).then(onChange).catch(showFailure())}
                        className={`flex items-center gap-1 ${post.liked ? 'text-rose-400' : 'hover:text-rose-300'} disabled:opacity-60`}>
                    <Heart size={15} fill={post.liked ? 'currentColor' : 'none'}/> {post.likes}
                </button>
                {linkToPost ? (
                    <Link to={`/feed/post/${post.id}`} className="flex items-center gap-1 hover:text-amber-300" data-testid="feed-comments-link"
                          title={t('feed.open')}>
                        <MessageCircle size={15}/> {t('feed.comments', {count: post.comments})}
                    </Link>
                ) : (
                    <span className="flex items-center gap-1"><MessageCircle size={15}/> {t('feed.comments', {count: post.comments})}</span>
                )}
                {!post.mine && loggedIn && (
                    <span className="ml-auto inline-flex items-center gap-2">
                        <TextReportButton subject={`post:${post.id}`}/>
                        {post.author && <BlockButton username={post.author}/>}
                    </span>
                )}
                {post.mine && (
                    <button type="button" onClick={remove} className="ml-auto flex items-center gap-1 text-xs text-rose-300 hover:underline"
                            data-testid="feed-delete">
                        <Trash2 size={13}/> {t('feed.delete')}
                    </button>
                )}
            </footer>
        </article>
    );
}

/** Paged loading of the post list: the page ends when the server returned fewer than page items; load(beforeId) takes earlier ones. */
function usePostList(load: (beforeId?: number) => Promise<{ posts: Post[]; page: number }>) {
    const [posts, setPosts] = useState<Post[] | null>(null);
    const [more, setMore] = useState(false);
    // A failed load says so with "Try again" (task 48.12): an empty list would read as "no posts yet".
    const [error, setError] = useState<UiMessage | null>(null);
    const [attempt, retry] = useRetry();

    useEffect(() => {
        let alive = true;
        setPosts(null);
        setError(null);
        load().then((r) => {
            if (!alive) return;
            setPosts(r.posts);
            setMore(r.posts.length >= r.page);
        }).catch((err) => alive && setError(loadFailure(err)));
        return () => {
            alive = false;
        };
    }, [load, attempt]);

    const loadMore = () => {
        const last = posts?.[posts.length - 1];
        if (!last) return;
        load(last.id).then((r) => {
            setPosts((prev) => [...(prev ?? []), ...r.posts]);
            setMore(r.posts.length >= r.page);
        }).catch(showFailure('common.networkError'));
    };
    const replace = (post: Post) => setPosts((prev) => prev && prev.map((p) => (p.id === post.id ? post : p)));
    const drop = (id: number) => setPosts((prev) => prev && prev.filter((p) => p.id !== id));
    const prepend = (post: Post) => setPosts((prev) => [post, ...(prev ?? [])]);
    return {posts, more, loadMore, replace, drop, prepend, error, retry};
}

/** Post list with a "more" button and a label for an empty list. */
function PostList({list, emptyKey}: { list: ReturnType<typeof usePostList>; emptyKey: 'feed.empty' | 'feed.noProfilePosts' }) {
    const {t} = useI18n();
    if (list.error) return <LoadFailed error={list.error} onRetry={list.retry} testId="feed-failed"/>;
    if (!list.posts) return null;
    if (list.posts.length === 0) return <p className="text-sm text-boxwood/70" data-testid="feed-empty">{t(emptyKey)}</p>;
    return (
        <div className="flex flex-col gap-3" data-testid="feed-list">
            {list.posts.map((p) => <PostCard key={p.id} post={p} onChange={list.replace} onRemoved={list.drop}/>)}
            {list.more && (
                <button type="button" onClick={list.loadMore} className="self-center text-sm text-amber-300 hover:underline" data-testid="feed-more">
                    {t('feed.more')}
                </button>
            )}
        </div>
    );
}

/** Subscription feed and the post field; requires sign-in. */
export function FeedPage() {
    const {t} = useI18n();
    const location = useLocation();
    const navigate = useNavigate();
    const initial = (location.state as { attach?: AttachmentDraft } | null)?.attach ?? null;
    const load = useCallback((beforeId?: number) => feedApi.following(beforeId), []);
    const list = usePostList(load);

    if (!getToken()) return <div className="w-full max-w-md mx-auto p-4"><GuestNotice text="feed.loginRequired" testId="feed-login"/></div>;

    return (
        <div className="max-w-2xl mx-auto w-full px-4 py-4 flex flex-col gap-3" data-testid="feed-page">
            <PageHeader icon={<Newspaper size={24}/>} title={t('feed.title')} description={t('feed.intro')} actions={<RulesLink/>}/>
            <Composer initial={initial} onPosted={(post) => {
                list.prepend(post);
                if (initial) navigate(location.pathname, {replace: true, state: null});
            }}/>
            <PostList list={list} emptyKey="feed.empty"/>
        </div>
    );
}

/** Post with comments. A held comment is not counted in the counter. */
export function PostPage() {
    const {t, date} = useI18n();
    const {postId} = useParams<{ postId: string }>();
    const navigate = useNavigate();
    const [post, setPost] = useState<Post | null>(null);
    const [comments, setComments] = useState<PostComment[]>([]);
    const [error, setError] = useState<UiMessage | null>(null);
    const [body, setBody] = useState('');
    const [flagged, setFlagged] = useState(false);
    const id = Number(postId);
    // A typed comment is not lost to a new release's reload (task 45.9).
    useReleaseHold(body.trim() !== '');

    useEffect(() => {
        feedApi.get(id).then((r) => {
            setPost(r.post);
            setComments(r.comments);
        }).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, [id]);

    const send = (e?: FormEvent, sendAnyway = false) => {
        e?.preventDefault();
        if (!body.trim()) return;
        setFlagged(false);
        feedApi.comment(id, body, sendAnyway).then((c) => {
            setComments((prev) => [...prev, c]);
            if (!c.held) setPost((prev) => prev && {...prev, comments: prev.comments + 1});
            setBody('');
            setError(null);
        }).catch((err) => {
            if (isTextFlagged(err)) setFlagged(true);
            else setError(errorMessage(err, 'common.networkError'));
        });
    };

    // An irreversible action asks first (task 46.4), like deleting the post itself.
    const removeComment = async (commentId: number) => (await confirmAction(t('feed.deleteCommentConfirm'))) && feedApi.removeComment(commentId).then(() => {
        setComments((prev) => prev.filter((c) => c.id !== commentId));
        setPost((prev) => prev && {...prev, comments: Math.max(0, prev.comments - 1)});
    }).catch(showFailure());

    return (
        <div className="max-w-2xl mx-auto w-full px-4 py-4 flex flex-col gap-3" data-testid="post-page">
            <Link to="/feed" className="text-sm text-amber-300 hover:underline flex items-center gap-1"><ArrowLeft size={14}/> {t('feed.back')}</Link>
            {post && <PostCard post={post} onChange={setPost} onRemoved={() => navigate('/feed')} linkToPost={false}/>}
            {post && (
                <section className="flex flex-col gap-2" data-testid="post-comments">
                    {comments.length === 0 && <p className="text-sm text-boxwood/60">{t('feed.noComments')}</p>}
                    {comments.map((c) => (
                        <div key={c.id} className="bg-black/20 rounded px-3 py-1.5 text-sm" data-testid="post-comment">
                            <div className="flex items-center justify-between gap-2 text-xs text-boxwood/60">
                                {c.author ? <Link to={`/profile/${encodeURIComponent(c.author)}`} className="font-bold text-boxwood/90 hover:underline">{c.author}</Link> : <span/>}
                                <span className="flex items-center gap-2">
                                    {c.created_at ? date(c.created_at, 'short') : ''}
                                    {c.can_delete && (
                                        <button type="button" onClick={() => void removeComment(c.id)} aria-label={t('feed.delete')} title={t('feed.delete')}
                                                className="text-rose-300"><Trash2 size={12}/></button>
                                    )}
                                </span>
                            </div>
                            <p className="whitespace-pre-wrap break-words">{c.body}</p>
                            {c.held && <HeldNote/>}
                            {!c.mine && getToken() && (
                                <span className="inline-flex items-center gap-2">
                                    <TextReportButton subject={`comment:${c.id}`}/>
                                    {c.author && <BlockButton username={c.author}/>}
                                </span>
                            )}
                        </div>
                    ))}
                    {flagged && <FlaggedNotice onRephrase={() => setFlagged(false)} onSendAnyway={() => send(undefined, true)}/>}
                    {getToken() && (
                        <form onSubmit={(e) => send(e)} className="flex items-end gap-2" data-testid="comment-form">
                            <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={2} maxLength={FEED_COMMENT_MAX}
                                      placeholder={t('feed.commentPlaceholder')} data-testid="comment-input"
                                      className="field flex-1 min-w-0 px-2 py-1 text-sm resize-none"/>
                            <button type="submit" className={buttonClasses('primary', 'md')} data-testid="comment-send">
                                {t('feed.comment')}
                            </button>
                        </form>
                    )}
                </section>
            )}
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
        </div>
    );
}

/** Player's posts in the profile. */
export function ProfilePosts({username}: { username: string }) {
    const {t} = useI18n();
    const load = useCallback((beforeId?: number) => feedApi.ofUser(username, beforeId), [username]);
    const list = usePostList(load);
    return (
        <section className="flex flex-col gap-2" data-testid="profile-posts">
            <h2 className="font-bold text-amber-200 flex items-center gap-1.5"><Newspaper size={16}/> {t('feed.profilePosts')}</h2>
            <PostList list={list} emptyKey="feed.noProfilePosts"/>
        </section>
    );
}
