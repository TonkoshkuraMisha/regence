# --- FILE: src/core/errors.py ---
"""
Errors for the client: a code + parameters, not ready text.

The server does not know the player's language - the text is assembled by the client from the message catalogues
of both languages, en and uk (frontend/src/i18n/messages/*.ts, the serverErrors section). Here every code has an English
template: it goes into the `message` field for logs, external API clients and in case the client
is outdated and does not know the code yet. The test tests/test_error_codes.py checks the registry against the client
catalogues:
codes and template parameters must match.

The HTTP response format: {"detail": {"code": "...", "params": {...}, "message": "..."}}.
The WebSocket event format: {"event": "error", "code": "...", "params": {...}, "message": "..."}.
Request validation errors (422) - a list {"type", "loc", "msg", "params"}; the schemas' own checks
use codes of this same registry in the type field (validation_error()).
"""

import string
from typing import Any

from fastapi import HTTPException
from pydantic_core import PydanticCustomError

ERROR_MESSAGES: dict[str, str] = {
    # --- general ------------------------------------------------------------------------------
    "internal_error": "Internal server error",
    "not_authenticated": "Could not validate credentials",
    "rate_limited": "Too many actions in a row, please wait a moment",
    "message_too_large": "The message is too long",
    # A game WebSocket message refused by its schema (src/api/ws_protocol.py, task 35.9).
    "unknown_action": "Unknown action {action} - please reload the page",
    "invalid_message": "Invalid {field} in the {action} message - please reload the page",
    # Too many password checks at once in this process (src/core/security.py): a short wait, then this refusal (503).
    "password_hashing_busy": "The server is busy, please try again in a few seconds",
    "engine_busy": "The engine is busy, please retry in a few seconds",
    "db_busy": "The server is busy, please try again in a moment",
    "game_session_busy": "The game is busy, please try again",
    "engine_rate_limited": "Too many engine requests, please try again in {retry_after} s",
    "daily_limit_reached": "The free daily limit of {limit} is used up, it renews in {hours} h",
    "engine_locked_in_game": "Engine analysis and hints are unavailable during a game against a person",
    "engine_locked_correspondence": "Engine analysis and hints are unavailable for the position of your correspondence game",
    "engine_locked_guest_ip": "A game against a person is in progress from this address — log in to use the engine",
    # The fair-play check could not run (Redis down, and no database answer or no token) - it fails closed (task 35.19).
    "engine_check_unavailable": "The engine is temporarily unavailable, please try again in a minute",
    # --- login and registration --------------------------------------------------------------------
    "captcha_failed": "The check that you are not a bot did not pass - please try again",
    "too_many_registrations": "Too many registrations from this address, please try again in {retry_after} s",
    "too_many_login_attempts": "Too many login attempts, please try again in {retry_after} s",
    "account_login_locked": "Too many failed login attempts for this account, please try again in {retry_after} s",
    "too_many_reconnects": "Too many reconnects, please try again in {retry_after} s",
    "too_many_guardian_attempts": "Too many wrong guardian codes - try again tomorrow, or ask for a new code by e-mail",
    "too_many_password_attempts": "Too many failed attempts, please try again in {retry_after} s",
    "username_reserved": "This name is reserved for a historical bot or a service page",
    "username_taken": "This username is already taken",
    "username_confusable": "This username looks like one that is already taken",
    "login_failed": "Incorrect username or password",
    "two_factor_required": "Enter the code from your authenticator app",
    "two_factor_invalid": "The code is wrong or already used",
    "two_factor_not_set_up": "Two-step sign-in is not set up",
    "two_factor_already_on": "Two-step sign-in is already on",
    "two_factor_use_password": "This account uses two-step sign-in: sign in with your password and code",
    "moderator_two_factor_required": "Moderation needs two-step sign-in: turn it on in the settings",
    "moderator_appointment_required": "This two-step setup is not confirmed for moderation: ask the site owner",
    "wrong_current_password": "The current password is incorrect",
    # A new password that is one of the most common ones or the player's own name (src/services/password_policy.py).
    "password_too_common": "This password is too common or matches your name - choose another one",
    "username_invalid_chars": "A name may contain only letters (Latin or Cyrillic), digits, “_” and “-”",
    "username_mixed_scripts": "A name cannot mix Latin and Cyrillic letters",
    "username_no_letters": "A name must contain at least one letter",
    "username_offensive": "This name could hurt other players: please choose another one",
    # --- positions and games ----------------------------------------------------------------------
    "invalid_fen": "Invalid FEN",
    "invalid_position": "The position is impossible under the rules of chess",
    "game_already_over": "The game is already over in this position",
    "invalid_history_move": "Invalid move in the history: {move}",
    "illegal_move": "Illegal move in this position: {move}",
    "puzzle_not_found": "Puzzle not found",
    "guess_position_not_found": "Position not found",
    "career_stage_unknown": "Unknown career tournament",
    "time_machine_event_unknown": "There is no such historical tournament",
    "career_stage_locked": "This career tournament is not open yet",
    "trainer_not_found": "Unknown trainer",
    "cannot_follow_self": "You cannot follow yourself",
    "cannot_challenge_self": "You cannot challenge yourself",
    "too_many_challenges": "Too many challenges, please try again in {retry_after} s",
    "cannot_message_self": "You cannot write to yourself",
    "cannot_block_self": "You cannot block yourself",
    "dm_closed": "This player does not accept messages from you",
    "dm_you_blocked": "You have blocked this player: unblock them to write",
    "dm_kid_mode": "Messages are turned off in kid mode",
    "feed_kid_mode": "Posts and comments are turned off in kid mode",
    "chat_kid_mode": "Only quick phrases can be sent here: a player in this chat is in kid mode",
    "chat_closed": "You cannot write to this player",
    "dm_empty": "The message is empty",
    "attachment_invalid": "This game, position or material cannot be attached",
    "post_empty": "The post is empty",
    "post_not_found": "Post not found",
    "comment_empty": "The comment is empty",
    "comment_closed": "The author does not accept comments from you",
    "comment_not_found": "Comment not found",
    "text_flagged": "This text looks offensive. Please rephrase it — or send it for a moderator to review",
    "posting_limited": "New players and players warned by a moderator can send at most {limit} of these per hour",
    "posting_daily_limit": "You can send at most {limit} of these in a day - try again tomorrow",
    "arena_not_found": "Arena not found",
    "arena_player_not_found": "This player does not play in this arena",
    "team_not_found": "Team not found",
    "report_invalid": "Invalid report",
    "report_self": "You cannot report yourself",
    "report_duplicate": "You already have an open report here",
    "report_not_found": "Report not found or already resolved",
    "appeal_not_flagged": "Your account is not flagged",
    "moderator_only": "Moderators only",
    "terms_not_accepted": "Accept the community rules and privacy summary to register",
    "guardian_consent_required": "A parent or guardian must agree and set a guardian code to register a player under 16",
    "guardian_code_wrong": "The guardian code is incorrect",
    # A new guardian code by e-mail (task 41.11): the account has no guardian code, or no address to send the link to.
    "guardian_code_not_set": "This account has no guardian code",
    "guardian_email_required": "No guardian e-mail is linked, so the code cannot be recovered by letter: contact support",
    "registration_invite_required": "Registration is by invitation only: enter your invite code",
    "registration_invite_invalid": "This invite code is invalid, expired or already used up",
    "beta_invite_not_found": "Invite not found",
    "feedback_not_found": "Message not found",
    "feedback_invalid": "Invalid message",
    "too_many_feedback": "Too many messages, please try again in {retry_after} s",
    "too_many_reports": "Too many reports, please try again in {retry_after} s",
    "transparency_period_invalid": "The report covers {periods} days",

    "too_many_webhooks": "Too many webhook deliveries, please try again in {retry_after} s",
    "session_not_found": "This device is not signed in",
    "too_many_invite_checks": "Too many attempts, please try again in {retry_after} s",
    "translation_helper_off": "Turn on translation helper mode in your profile first",
    "blindfold_not_allowed": "Blindfold play is only for unrated games",
    "mini_game_not_found": "No such game",
    "mini_game_bad_position": "Invalid position for this game",
    "mini_game_illegal_move": "This move is not allowed by the rules of the game",
    "mini_game_over": "The game is already over",
    "mini_room_not_found": "This game room does not exist or has expired",
    "mini_room_full": "Both seats in this game are already taken",
    "mini_room_not_player": "You are not playing in this game",
    "mini_room_waiting": "Wait for the opponent to join",
    "mini_room_not_your_turn": "It is not your turn",
    "mini_room_stale": "The position has changed: the move was already made",
    "mini_room_busy": "The game is busy, try again",
    "mini_room_in_progress": "The game is not over yet",
    "chess960_bad_position": "There is no such starting position (0-959)",
    "not_chess960_game": "This game is not Fischer random chess",
    "exam_section_unknown": "There is no such exam test",
    "exam_section_empty": "There are no positions for this test yet",
    "exam_question_unknown": "This position is not part of this test",
    "repertoire_not_found": "Repertoire not found",
    "library_collection_not_found": "Collection not found",
    "library_game_not_found": "Game not found in the library",
    "repertoire_starter_not_found": "No such starter repertoire",
    "repertoire_limit": "You can have at most {limit} repertoires",
    "repertoire_too_large": "A repertoire can hold at most {limit} moves",
    "repertoire_bad_pgn": "No lines from the initial position were found in this PGN",
    "repertoire_move_not_found": "This move is not in the repertoire",
    "writing_banned": "A moderator has suspended your messages and texts for other players until {until}",
    "study_room_not_found": "Study room not found",
    "study_host_only": "Only the host can do this",
    "study_bad_position": "This position is not possible",
    "study_empty_message": "The message is empty",
    "text_offensive": "This text looks offensive - please rephrase it",
    "study_busy": "The room is busy right now - try again",
    "feature_paused": "This part of the site is paused for a short while - please try again later",
    "study_bad_question": "The question needs correct answers",
    "study_bad_answer": "Pick one of the options or make a move on the board",
    "study_question_closed": "The question is closed",
    "study_room_full": "The room is full ({max} players)",
    "study_bad_material": "A lesson needs 1 to {max} steps",
    "study_material_not_found": "Material not found",
    "study_materials_full": "You keep {max} materials already: delete one to save a new one",
    "team_name_invalid": "A team name must be {min} to {max} characters long",
    "team_name_taken": "This team name is already taken",
    "name_reserved": "A name cannot start with {prefix}",
    "team_already_member": "You are already in a team",
    "team_kid_mode": "In kid mode you cannot create a team",
    "team_not_member": "You are not in a team",
    "arena_finished": "This arena is over",
    "arena_not_running": "This arena is not running",

    "arena_pairing_closed": "The last start of this arena has passed: the remaining games are being finished",
    "arena_no_abort": "An arena game cannot be aborted: a missing first move counts as a loss",
    "arena_no_rematch": "An arena game has no rematch: the next opponent is found in the tournament",
    "arena_fair_play": "Arenas are closed while your account is flagged by the fair-play system",
    "arena_not_joined": "Join the arena first",
    "arena_match_no_leave": "A conference match board cannot be left",
    "arena_chat_empty": "Write something first",
    "arena_chat_participants_only": "Only the participants of the tournament write in its chat",
    "arena_chat_audience_only": "The chat of this tournament is open only to its audience",
    "arena_chat_kid_mode": "The tournament chat is off in kid mode",
    "arena_chat_flagged": "This message looks offensive - please rephrase it",
    "arena_chat_unavailable": "The chat is unavailable right now, please try again",
    # Custom tournaments (sprint 47, src/services/event_rules.py and events.py).
    "events_off": "Custom tournaments are not available yet",
    "event_not_found": "Tournament not found",
    "event_fair_play": "Tournaments cannot be organised while your account is flagged by the fair-play system",
    "event_daily_limit": "At most {max} new tournaments a day — try again tomorrow",
    "event_entry_only": "This tournament is entered from its own page",
    "event_full": "The tournament is full: {max} players",
    "event_cancelled": "The organiser cancelled this tournament",
    "event_removed": "The organiser removed you from this tournament",
    "event_tiebreaks_invalid": "Choose each tie-break once, from the list",
    "event_remove_self": "The organiser cannot remove themselves - leave the tournament instead",
    "event_reason_invalid": "Choose why the player is removed",
    "event_pairs_limit": "At most {max} pairs can be kept apart",
    "event_pair_self": "The organiser cannot choose whom they avoid",
    "event_pair_invalid": "Choose two different players",
    "event_pairs_swiss_only": "Pairs are kept apart only in a Swiss tournament",
    "event_pairs_changes": "The pairs kept apart can be changed at most {max} times in one tournament",
    "event_log_closed": "The organiser's log is shown to the tournament's players",
    "event_club_only": "Only the coach and the students of the club can enter this tournament",
    "event_team_only": "Only the members of the team can enter this tournament",
    "event_invite_only": "This tournament is by invitation only",
    "event_code_invalid": "Wrong entry code",
    "event_invite_unknown": "No player named {name}",
    "event_audience_invalid": "Choose the club or the team the tournament is for",
    "event_invites_invalid": "Invite from 1 to {max} players",
    "event_checkin_closed": "Presence is confirmed in the minutes before the start",
    "event_checkin_invalid": "Check-in is from 0 to {max} minutes before the start",
    "event_late_rounds_invalid": "Late entry can stay open up to round {max}",
    "event_late_entry_closed": "Entry closed after round {round}",
    "event_withdrawn": "You left this tournament",
    "event_round_gap_invalid": "The pause between rounds is from 0 to {max} minutes",
    "event_skip_closed": "There is no round left to sit out",
    "event_byes_used": "You can sit out at most {max} rounds",
    "event_organizer_only": "Only the organiser can do this",
    "event_cancel_closed": "A tournament can be cancelled only before its start",
    "event_kid_mode_text": "In kid mode a tournament has no description",
    "event_limit": "You can have at most {max} tournaments ahead at once — play more games to organise more",
    "event_players_invalid": "A tournament you organise can have from {min} to {max} players",
    "event_start_invalid": "The start must be at least {minutes} minutes from now and within {days} days",
    "event_length_invalid": "An arena lasts from {min} to {max} minutes",
    "event_rounds_invalid": "A Swiss tournament has from {min} to {max} rounds",
    "event_title_invalid": "The name of a tournament is {min} to {max} characters long",
    "match_entry_closed": "Entry to this conference match is closed: the line-ups are set",
    "match_no_conference": "Choose your country in the profile to play for your conference",
    "match_wrong_conference": "Only players of the two conferences of this match can enter it",
    "berserk_unavailable": "Berserk is not available in this game",
    "berserk_too_late": "Berserk is only possible before your first move",
    "arena_reminder_too_late": "This arena has already started",
    "country_unknown": "Unknown country code",
    "country_change_too_soon": "You can change your conference once a season: the next change is possible next month",
    "tablebase_unavailable": "Endgame tables are unavailable, please try again later",
    "tablebase_too_many_pieces": "Endgame tables cover at most {max} pieces",
    "puzzle_not_active": "This puzzle is no longer active: open the next one",
    "no_puzzles_available": "No suitable puzzles right now",
    "unknown_theme": "Unknown theme: {theme}",
    "unknown_book": "Unknown puzzle book: {book}",
    "invalid_timed_leaders": "Unknown timed-run length or leaderboard scope",
    "invalid_timed_minutes": "A timed run lasts 3 or 5 minutes",
    "timed_run_not_active": "No timed run in progress: start a new one",
    "timed_run_over": "The timed run is over",
    "training_target_required": "Choose either a theme or a section",
    "unknown_section": "Unknown section: {section}",
    "unknown_goal": "Unknown goal: {goal}",
    "invalid_stage": "A stage is from 1 to 4",
    "unknown_drill_kind": "Unknown exercise type: {kind}",
    "drill_not_active": "This exercise is no longer active: open the next one",
    "drill_wrong_step": "This step of the exercise is already done",
    "invalid_square": "Invalid square: {square}",
    "drill_not_a_choice": "Choose one of the three offered moves",
    "unknown_drill": "Unknown exercise: {drill}",
    "illegal_history_move": "Illegal move in the history: {move}",
    "empty_moves": "The move list is empty",
    "invalid_player_color": "Invalid player color",
    "invalid_result": "Invalid game result",
    "flag_winner_required": "For a flag fall, specify which side won on time",
    "termination_required": "The game is not over on the board: specify termination ('resignation' or 'timeout')",
    "game_not_found": "Game {game_id} not found",
    "game_not_finished": "Game {game_id} is not finished yet",
    "pgn_not_found": "Game {game_id} or its PGN not found",
    "pgn_parse_failed": "Could not parse the game PGN",
    "game_init_failed": "Could not initialize the game state",
    "user_not_found": "User {username} not found",
    # --- bots, workshop, ladder ----------------------------------------------------------------
    "bot_not_found": "Bot '{bot_id}' not found",
    "guest_not_found": "There is no such master of the past",
    "config_or_personality": "Specify either config or personality_id, not both",
    "bot_opening_unknown": "This opening is not in the openings table",
    "login_required_for_personality": "Log in to play against a saved opponent",
    "custom_opponent_missing": "A workshop opponent needs a personality_id or a name",
    "ladder_game_missing": "The ladder game was not started or is out of date",
    "ladder_game_mismatch": "The game does not match the open ladder game",
    "personality_limit": "No more than {max} opponents in the workshop — delete some",
    "personality_duplicate": "An opponent with this name already exists",
    "personality_name_reserved": "This name belongs to a historical bot or a champion",
    "personality_not_found": "Opponent not found",
    # --- matchmaking and challenges ----------------------------------------------------------------------
    "invalid_time_control": "Invalid time control",
    "self_in_game": "You are already playing a game",
    "server_draining": "The server is restarting - new games start again shortly",
    "opponent_in_game": "The opponent is already playing another game",
    "players_busy": "The player is already starting another game, please try again",
    "self_play": "You cannot play against yourself",
    "player_not_found": "Player not found",
    "own_challenge": "You cannot accept your own challenge",
    "challenge_gone": "The challenge is no longer active or was accepted by another player",
    "rating_out_of_range": "Your rating {rating} is outside the challenge range ({min}–{max})",
    # A hidden child's challenge (task 39.214a): the range would give the child's rating away.
    "rating_outside_challenge": "Your rating is outside the challenge range",
    "invite_invalid": "The invitation is invalid or has expired",
    # --- supporting the project (task 25.4) -----------------------------------------------------------------
    "sponsor_claim_invalid": "Choose one of the listed ways and give the transaction id or the platform name",
    "patreon_off": "The Patreon webhook is not set up on this site",
    "patreon_signature_invalid": "The webhook signature does not match",
    "patreon_body_invalid": "The webhook body is not valid JSON",
    # --- the mail provider's delivery webhook (task 41.1) ------------------------------------------------------
    "mail_webhook_off": "The mail delivery webhook is not set up on this site",
    "mail_webhook_unauthorized": "The mail delivery webhook token does not match",
    "mail_webhook_body_invalid": "The mail delivery webhook body is not a JSON event or list of events",
    # --- correspondence games (task 17.2) --------------------------------------------------------------------
    "correspondence_days_invalid": "{days} days per move is not one of the offered choices",
    # Correspondence vacation (task 35.19): one at a time; at most the days left this year.
    "vacation_active": "You are already on vacation",
    "vacation_days_invalid": "Choose from 1 to {left} days of vacation",
    "correspondence_game_limit": "You already have {max} correspondence games in progress",
    "correspondence_challenge_limit": "You already have {max} challenges waiting — cancel some first",
    "correspondence_challenge_pending": "Your challenge to this player is still waiting for an answer",
    "challenge_closed": "This player does not accept challenges from you",
    "contact_you_blocked": "You have blocked this player: unblock them first",
    "club_join_closed": "You cannot join this club",
    "simul_join_closed": "You cannot join this simul",
    "not_a_player": "Only the players of this game can do that",
    "not_your_turn": "It is not your move",
    "move_out_of_sync": "The game has changed since you opened it — reload it to see the latest move",
    # --- simultaneous exhibitions (task 17.2) ----------------------------------------------------------------
    "simul_not_found": "There is no such simul",
    "simul_boards_invalid": "A simul has from {min} to {max} boards",
    "simul_limit": "You already host a simul: finish or cancel it first",
    "simul_not_open": "The simul has already started or ended",
    "simul_full": "All {max} boards of this simul are taken",
    "own_simul": "You host this simul",
    "simul_host_only": "Only the host can do that",
    "simul_empty": "Nobody has joined the simul yet",
    "simul_not_running": "The simul is not being played: it has not started or has already ended",
    # --- statement of reasons and appeal (DSA) -------------------------------------------------------------
    "decision_appeal_invalid": "This decision cannot be appealed: it is not about you, or the time to appeal has passed",
    "appeal_same_moderator": "Another moderator must review an appeal against your own decision",
    "moderation_note_required": "Write the reason for this decision: it goes to the moderation log",
    # --- sign-in with Google (task 23.4) ------------------------------------------------------------------
    "oauth_off": "Sign-in with {provider} is not set up on this site",
    "oauth_cancelled": "Sign-in with {provider} was cancelled",
    "oauth_failed": "{provider} could not confirm the sign-in, please try again",
    "oauth_busy": "{provider} asked us to wait — please try again in a minute",
    "oauth_expired": "The sign-in took too long — please start again",
    "oauth_account_closed": "This account is closed or waiting for deletion",
    "oauth_last_method": "Add an e-mail first: without it you could not sign in after unlinking {provider}",
    "oauth_already_registered": "This {provider} account already has an account here — sign in with {provider}",
    "oauth_identity_taken": "This {provider} account is already linked to another account here",
    "oauth_other_account": ("The account with this e-mail is already linked to a different {provider} account — "
                            "sign in with that one"),
    # --- web push (task 24.2) --------------------------------------------------------------------------------
    "push_off": "System notifications are not set up on this site",
    "push_subscription_invalid": "The browser gave an invalid push subscription",
    # --- coaching clubs (task 25.3) --------------------------------------------------------------------------
    "club_guardian_email_required": "A child joins with a guardian's consent: confirm their e-mail in the settings first",
    "club_coach_not_verified": "A child can join only the club of a coach the site has checked",
    "club_kid_mode": "In kid mode you cannot open a club, change its texts or give homework",
    "club_not_found": "There is no such club, or you are not in it",
    "club_name_invalid": "A club name must be {min} to {max} characters long",
    "club_limit": "You already lead {max} clubs",
    "club_code_invalid": "This invite code does not open any club — ask the coach for a new link",
    "club_code_busy": "Could not make an invite code, please try again",
    "club_full": "The club already has {max} students",
    "own_club": "You lead this club",
    "club_coach_only": "Only the coach can do that",
    # The club table for an outside site (task 41.34): no such club, no key or a wrong one - one answer for all three.
    "club_table_unavailable": "There is no such club table, or the key is wrong",
    "club_not_member": "This player is not a student of the club",
    "club_title_invalid": "A homework title must be 1 to {max} characters long",
    "club_assignment_invalid": "A homework has 1 to {max} exercises from the site's list",
    "club_assignment_not_found": "There is no such homework",
    "club_due_past": "The due date must be in the future",
    "club_assignments_daily": "A club gets at most {max} homeworks a day",
    # --- actions in a game (WebSocket) ----------------------------------------------------------------
    "spectate_unavailable": "The game is already over or was not found",
    "session_store_unavailable": "Sign-in is briefly unavailable, please try again in a moment",
    "spectators_full": "This game has as many spectators as it can take - try again a little later",
    "chat_forbidden": "Only the players of the game can write in its chat",
    "chat_game_over": "The chat of this game is closed: the game ended a while ago",
    "draw_offer_too_soon": "A draw can be offered once per move",
    "draw_offer_before_moves": "A draw can be offered once both players have moved",
    "game_not_in_progress": "The game is not in progress",
    "abort_too_late": "The game can only be aborted before move 2",
    "no_draw_offer": "There is no draw offer to accept",
    # The opponent left (task 41.4): a win or a draw is claimed only after they have been gone claim_after_ms.
    "claim_too_early": "The opponent is still within the time to come back",
    "no_rematch_offer": "There is no rematch offer to accept",
    # --- tournaments ---------------------------------------------------------------------------------------
    "account_in_game": "Finish your current game before deleting the account",
    "account_in_correspondence": "Finish or resign your correspondence and simul games before deleting the account",
    "account_game_starting": "A game is starting for you right now: try deleting the account again in a few seconds",
    "account_deletion_pending": "This account is scheduled for deletion on {delete_after}. You can restore it until then",
    "email_taken": "This e-mail is already linked to another account",
    "email_undeliverable": "Letters to this e-mail do not arrive - the mail server refused them. Use another address",
    "email_link_invalid": "The link is invalid, expired or already used",
    "too_many_emails": "Too many letters requested, try again later",
    "lesson_progress_limit": "Too many lessons in progress (limit {max})",
    "endgame_review_limit": "Too many endgame positions in review (limit {max})",
    "tournament_not_found": "Tournament not found",
    "tournament_active_exists": "This career step already has a tournament in progress — finish it first",
    "tournament_size_invalid": "This format needs {sizes} participants",
    "tournament_participants_count": "Choose {expected} opponents",
    "tournament_participant_unknown": "Unknown participant: {participant}",
    "tournament_participant_duplicate": "A participant is listed twice: {participant}",
    "tournament_game_closed": "This tournament game is already finished",
    "tournament_game_mismatch": "The game does not match your tournament game",
    "tournament_game_not_started": "Start your tournament game from the tournament page",
    "tournament_game_abort_unavailable": "This game can no longer be aborted: another of your games has started since, "
                                         "or it was left too long",
    # A ladder cancel that names a game whose session is gone (task 39.158): another ladder game started since, or the
    # session outlived its lifetime - nothing is cancelled, the board keeps the game.
    "ladder_game_abort_unavailable": "This ladder game can no longer be aborted: another of your ladder games has "
                                     "started since, or it was left too long",
    "save_id_taken": "This game save belongs to another account",
    # --- game import from other sites (task 24.1) ----------------------------------------------------
    "import_rate_limited": "Too many imports, please try again in {retry_after} s",
    "import_source_unknown": "Unknown site",
    "import_username_invalid": "Enter a username from the site: letters, digits, “_” and “-”",
    "import_player_not_found": "No player with this username was found on the site",
    "import_source_busy": "The site limits requests right now, please try again in {retry_after} s",
    "import_source_unavailable": "The site did not respond, please try again later",
    "import_limit_reached": "You already have {max} imported games — delete some to import new ones",
    "import_pgn_too_large": "The PGN is too large (up to {max_kb} KB)",
    "import_pgn_empty": "No standard chess games with moves were found in the PGN",
    "import_player_not_in_pgn": "No game in the PGN has a player named “{player}”",
    "imported_game_not_found": "Imported game not found",
    # --- open data (task 24.3) ---------------------------------------------------------------------
    "public_api_rate_limited": "Too many requests to the public API, please try again in {retry_after} s",
    "calibration_run_not_found": "Calibration log not found",
}


def template_params(code: str) -> set[str]:
    """Parameter names in the English template of a code."""
    return {name for _, name, _, _ in string.Formatter().parse(ERROR_MESSAGES[code]) if name}


def error_payload(code: str, **params: Any) -> dict[str, Any]:
    """The error body for the client; an unknown code is a programmer error, not a player error."""
    if code not in ERROR_MESSAGES:
        raise KeyError(f"Unknown error code: {code}")
    missing = template_params(code) - params.keys()
    if missing:
        raise KeyError(f"Error code {code} needs params: {sorted(missing)}")
    return {"code": code, "params": params, "message": ERROR_MESSAGES[code].format(**params)}


class DomainError(Exception):
    """
    An expected refusal of business logic with a code for the client. Services raise it without knowing about HTTP;
    the API turns it into a response of the needed status via to_http().
    """

    def __init__(self, code: str, **params: Any):
        self.payload = error_payload(code, **params)
        super().__init__(self.payload["message"])

    @property
    def code(self) -> str:
        code: str = self.payload["code"]
        return code

    @property
    def params(self) -> dict[str, Any]:
        params: dict[str, Any] = self.payload["params"]
        return params

    @property
    def message(self) -> str:
        message: str = self.payload["message"]
        return message

    def to_http(self, status_code: int, headers: dict[str, str] | None = None) -> HTTPException:
        return ApiError(status_code, self.code, headers=headers, **self.params)


class DomainValueError(DomainError, ValueError):
    """Invalid input data (position, moves, PGN): a code for the client and compatibility with ValueError."""


class ApiError(HTTPException):
    """HTTPException with a code: detail = {"code", "params", "message"}."""

    def __init__(self, status_code: int, code: str, *, headers: dict[str, str] | None = None, **params: Any):
        payload = error_payload(code, **params)
        super().__init__(status_code=status_code, detail=payload, headers=headers)
        self.code = code
        self.params = params


def validation_error(code: str, **params: Any) -> PydanticCustomError:
    """An error of the schema's own check: in the 422 response its type is a registry code, params - parameters."""
    error_payload(code, **params)  # check the code and parameters
    # pydantic substitutes the {name} template from context itself - with the same syntax as ours.
    return PydanticCustomError(code, ERROR_MESSAGES[code], params or None)


def validation_error_items(errors: Any) -> list[dict[str, Any]]:
    """
    Request validation errors for the 422 response: the type (for own checks - a registry code), the path to the field,
    the English text and the check parameters (min_length, ge and similar constraints). The submitted value
    (input) is not returned.
    """
    items = []
    for error in errors:
        ctx = error.get("ctx") or {}
        params = {key: value for key, value in ctx.items() if isinstance(value, (str, int, float, bool))}
        items.append({
            "type": error.get("type", "value_error"),
            "loc": [part for part in error.get("loc", ()) if isinstance(part, (str, int))],
            "msg": str(error.get("msg", "")),
            "params": params,
        })
    return items
