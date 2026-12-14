// --- FILE: frontend/src/components/chessboard/hooks/useOwnProfile.ts ---
// The signed-in player as the board needs them (task 48.13, step 7 - moved out of Chessboard.tsx unchanged), from
// GET /profile/me (services/account.ts) once on mount: the id (to leave one's own challenge out of the lobby), the name
// (the player card, the chat, a bot game's saved snapshot) and the blitz rating (the card before a bot game; in a game
// against a human the server's rating for exactly that game's category replaces it, applyMatchFoundSnapshot). A guest
// gets no request. usernameRef holds the same name for socket handlers that read it later (useGameSocket).

import {useEffect, useRef, useState} from 'react';
import type {MutableRefObject} from 'react';
import {accountApi} from '../../../services/account';
import {getToken} from '../../../services/authToken';
import {quietFailure} from '../../../services/failures';

/** The rating on the player card until the profile arrives, and for a profile without a blitz rating. */
export const DEFAULT_CARD_RATING = 1200;

export interface OwnProfile {
    userId: number | null;
    username: string;
    usernameRef: MutableRefObject<string>;
    rating: number;
}

export function useOwnProfile(): OwnProfile {
    const [userId, setUserId] = useState<number | null>(null);
    const [username, setUsername] = useState('');
    const usernameRef = useRef('');
    const [rating, setRating] = useState(DEFAULT_CARD_RATING);
    useEffect(() => {
        if (!getToken()) return;
        accountApi.me()
            .then((data) => {
                if (!data) return;
                setUserId(data.id);
                if (data.username) {
                    setUsername(data.username);
                    usernameRef.current = data.username;
                }
                if (data.blitz_rating) setRating(data.blitz_rating);
            })
            .catch(quietFailure('own profile for the player card'));
    }, []);
    return {userId, username, usernameRef, rating};
}
