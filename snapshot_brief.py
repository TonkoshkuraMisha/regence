#!/usr/bin/env python3
# --- FILE: snapshot_brief.py ---
"""
The review brief and the area packs of the project snapshot (make_snapshot.py, task 48.29).

The core snapshot gives a reviewer the rules and the live-game core in full; this module gives them the rest of what a
grounded report on "what exists, what is missing, where the defects are" needs, computed from the repository itself
(git, the tracked files and their docstrings - no hand-kept list goes stale):

- review_instructions: the reviewer's task, the report's format (exists / missing / defects with P0-P3 and file:line),
  the ten bug classes of docs/STANDARD.md ("Daily cold audit") and how to ask for more files;
- the inventories: the plan's open tasks (ToDo.md via project_status.parse_plan), every source module with its size,
  the first sentence of its docstring or top comment and how many test files name it, the HTTP and WebSocket routes
  with their dependencies (fair play, limits, auth), the database tables with their foreign keys, the settings with
  their defaults (secret values masked), the Celery beat schedule, the coverage floors of scripts/dev/coverage_floor.py,
  the largest files, the change hotspots and recent fixes from git, and per-file risk markers (broad except, type
  ignores, lint suppressions, TODO);
- AREAS: the project split by subject (the module map of CLAUDE.md) - `make_snapshot.py --area <name>` writes an area's
  code and tests whole, and the "other-server" and "other-client" areas hold every source file no named area claims,
  so the area packs together cover all the code.

Everything here is pure reading of files and git; nothing is written. The test is tests/test_snapshot_brief.py.
"""

from __future__ import annotations

import ast
import fnmatch
import re
import subprocess
from collections import Counter
from pathlib import Path

# Source roots of the module catalogue and the area packs; lesson content and the translation catalogs are data.
SOURCE_PREFIXES = ("src/", "frontend/src/", "scripts/")
SOURCE_SUFFIXES = (".py", ".ts", ".tsx", ".mjs", ".sh")
DATA_PARTS = ("/content/", "/i18n/messages/")
# How long one catalogue summary may be, in characters.
SUMMARY_CHARS = 110
# Rows of the "top N" tables (largest files, hotspots, risk markers).
TOP_ROWS = 30
# Commits read for the change hotspots, and recent fix commits listed.
HOTSPOT_COMMITS = 400
RECENT_FIXES = 40
# Setting names whose default value is never printed.
SECRET_NAME_RE = re.compile(r"SECRET|PASSWORD|TOKEN|KEY|DSN|PRIVATE", re.I)
# Markers worth a reviewer's look: each is a place where a check was switched off or an error may be swallowed.
RISK_MARKERS: dict[str, re.Pattern[str]] = {
    "broad except": re.compile(r"except\s+(Exception|BaseException)\b|except\s*:"),
    "type ignore": re.compile(r"#\s*type:\s*ignore|@ts-(ignore|expect-error)|\bas any\b"),
    "lint off": re.compile(r"#\s*noqa|eslint-disable"),
    "todo": re.compile(r"\b(TODO|FIXME|XXX|HACK)\b"),
}

# The project by subject (CLAUDE.md, "Map of key modules"): sources and tests as fnmatch patterns on posix paths. A file
# may sit in two areas. Every server module under src/ belongs to a named area (tests/test_snapshot_brief.py holds it):
# a new module is added here, or its pack would be the catch-all "other-server" a reviewer never asks for.
AREAS: dict[str, tuple[str, list[str], list[str]]] = {
    "live-game": ("Live PvP game: protocol, moves, clocks, results, rating, matchmaking, presence, fair play", [
        "src/api/websockets.py", "src/api/ws_protocol.py", "src/api/fair_play.py", "src/api/watch.py",
        "src/services/game_state.py", "src/services/game_engine.py", "src/services/game_record.py",
        "src/services/game_summary.py", "src/services/game_chat_log.py", "src/services/matchmak*.py",
        "src/services/connection_manager.py", "src/services/rating*.py", "src/services/elo.py",
        "src/services/anticheat.py", "src/services/engine_match.py", "src/services/drain.py", "src/services/odds.py",
        "src/services/lag_probe.py",
        "src/services/presence*.py", "src/services/direct_challenge.py", "src/services/played_games.py",
        "src/services/pgn_export.py", "src/services/engine_position_guard.py",
        "frontend/src/services/gameSocket.ts", "frontend/src/services/wsProtocol.ts",
        "frontend/src/services/connectionState.ts", "frontend/src/services/socketListen.ts",
        "frontend/src/services/activeGame.ts", "frontend/src/services/lobby.ts", "frontend/src/services/presence.ts",
        "frontend/src/services/watch.ts", "frontend/src/services/gameSummary.ts",
        "frontend/src/components/chessboard/hooks/useGameSocket.ts", "frontend/src/components/chessboard/hooks/useClock.ts",
        "frontend/src/components/chessboard/hooks/usePremoves.ts", "frontend/src/components/SiteGameRoute.tsx",
        "frontend/src/components/nav/ActiveGameBar.tsx", "frontend/src/components/PresenceDot.tsx",
        "frontend/src/components/ServerDrainBanner.tsx", "frontend/src/components/watch/*",
    ], ["tests/test_game_*", "tests/test_ws*", "tests/test_matchmak*", "tests/test_rating*", "tests/test_clock*",
        "tests/test_anticheat*", "tests/test_engine_match*", "tests/test_engine_position_guard*", "tests/test_drain*",
        "tests/integration/*",
        "tests/test_elo*", "tests/test_lag_probe*",
        "tests/test_presence*", "tests/test_direct_challenge*", "tests/test_played_games*", "tests/test_watch*",
        "frontend/src/services/__tests__/gameSocket*", "frontend/src/services/__tests__/presence*",
        "frontend/src/services/__tests__/socketListen*", "frontend/src/components/chessboard/hooks/__tests__/use*Game*",
        "frontend/src/components/chessboard/hooks/__tests__/useClock*",
        "frontend/src/components/chessboard/hooks/__tests__/usePremoves*"]),
    "bots": ("Historical bots, personalities, style rules, calibration, house bots", [
        "src/services/bots/*", "src/api/bots.py", "src/api/personalities.py", "src/services/house_bots.py",
        "src/services/live_bot_games.py", "src/services/endgame_opponent.py",
        "frontend/src/components/chessboard/hooks/useBotGame*.ts", "frontend/src/services/bot*.ts",
        "frontend/src/services/personalities.ts", "frontend/src/services/pendingBotSave.ts",
    ], ["tests/test_bot*", "tests/test_personalit*", "tests/test_style*", "tests/test_house_bot*",
        "tests/test_live_bot_games*", "tests/test_endgame_opponent*", "frontend/src/services/__tests__/botGame*",
        "frontend/src/services/__tests__/personalities*", "frontend/src/services/__tests__/pendingBotSave*"]),
    "mentor": ("Mentor, coach, analysis, move check, positional features, themes, skill map, x-ray", [
        "src/services/mentor_service.py", "src/services/positional.py", "src/services/coach*.py",
        "src/services/move_check.py", "src/services/eval_store.py", "src/services/mapped_file.py", "src/services/themes.py",
        "src/services/theme_detectors.py",
        "src/services/analysis_service.py", "src/services/tablebase.py", "src/services/beauty.py",
        "src/services/skills.py", "src/api/analysis.py", "src/api/themes.py", "src/api/skills.py",
        "frontend/src/components/chessboard/hooks/useCoachMode.ts", "frontend/src/services/coach*.ts",
        "frontend/src/services/analysis.ts", "frontend/src/services/tablebase.ts", "frontend/src/services/themes.ts",
        "frontend/src/services/skills.ts", "frontend/src/components/SkillMap.tsx", "frontend/src/components/xray/*",
        "frontend/src/services/xray/*",
    ], ["tests/test_mentor*", "tests/test_coach*", "tests/test_positional*", "tests/test_move_check*",
        "tests/test_themes*", "tests/test_theme_*", "tests/test_analysis*", "tests/test_tablebase*",
        "tests/test_beauty*", "tests/test_skills*", "frontend/src/services/__tests__/coach*",
        "frontend/src/services/__tests__/themes*"]),
    "puzzles": ("Puzzles, trainers, trainer games, drills, workouts, exams", [
        "src/services/puzzle*.py", "src/services/personal_puzzles.py", "src/services/defense_drills.py",
        "src/services/drill_generator.py", "src/services/generated_drills.py", "src/services/mate_patterns.py",
        "src/services/mate_finder.py", "src/services/workout*.py", "src/services/exam.py",
        "src/services/mini_game*.py", "src/api/puzzles.py", "src/api/trainers.py", "src/api/workout.py",
        "src/api/exam.py", "src/api/mini_game*.py",
        "frontend/src/components/puzzles/*", "frontend/src/services/puzzles*.ts",
        "frontend/src/components/trainers/*", "frontend/src/trainers/*", "frontend/src/services/trainers.ts",
        "frontend/src/services/workout.ts", "frontend/src/services/exam.ts", "frontend/src/services/miniGame*.ts",
        "frontend/src/services/tools.ts", "frontend/src/components/WorkoutPage.tsx",
        "frontend/src/components/ExamPage.tsx",
    ], ["tests/test_puzzle*", "tests/test_*drill*", "tests/test_mate_pattern*", "tests/test_mate_finder*",
        "tests/test_workout*", "tests/test_trainer*", "tests/test_exam*", "tests/test_mini_game*",
        "tests/test_save_puzzles*", "frontend/src/components/puzzles/__tests__/*",
        "frontend/src/components/trainers/__tests__/*", "frontend/src/trainers/__tests__/*"]),
    "tournaments": ("Tournaments, custom events, Swiss, ladder, time machine, legends, simuls", [
        "src/services/tournament*.py", "src/services/time_machine.py", "src/services/ladder.py",
        "src/services/events.py", "src/services/event_rules.py", "src/services/simul*.py",
        "src/services/swiss_pairing.py", "src/services/tiebreaks.py", "src/services/legends_*.py",
        "src/api/tournaments.py", "src/api/events.py", "src/api/ladder.py", "src/api/simuls.py",
        "frontend/src/components/tournaments/*", "frontend/src/components/events/*", "frontend/src/services/events.ts",
        "frontend/src/services/eventWizard.ts", "frontend/src/services/tournament*.ts",
        "frontend/src/components/simuls/*", "frontend/src/services/simuls.ts", "frontend/src/services/ladder.ts",
        "frontend/src/services/timeMachine.ts", "frontend/src/services/masters.ts",
        "frontend/src/components/nav/TournamentTabs.tsx", "frontend/src/components/PodiumCup.tsx",
    ], ["tests/test_tournament*", "tests/test_event*", "tests/test_ladder*", "tests/test_time_machine*",
        "tests/test_simul*", "tests/test_swiss*", "tests/test_tiebreak*", "tests/test_legends*", "tests/test_masters*",
        "frontend/src/components/tournaments/__tests__/*", "frontend/src/components/events/__tests__/*",
        "frontend/src/services/__tests__/eventWizard*", "frontend/src/services/__tests__/tournamentResults*"]),
    "arenas": ("Arenas, schedule, conferences, conference matches, awards", [
        "src/services/arena*.py", "src/services/conference*.py", "src/api/arenas.py", "src/api/conferences.py",
        "frontend/src/components/arena/*", "frontend/src/services/arenas.ts", "frontend/src/services/conferences.ts",
    ], ["tests/test_arena*", "tests/test_conference*", "frontend/src/components/arena/__tests__/*"]),
    "variants": ("Chess960 and correspondence games", [
        "src/services/chess960.py", "src/services/correspondence*.py", "src/api/chess960.py",
        "src/api/correspondence.py", "frontend/src/components/chess960/*", "frontend/src/components/correspondence/*",
        "frontend/src/services/chess960.ts", "frontend/src/services/correspondence.ts",
    ], ["tests/test_chess960*", "tests/test_correspondence*", "tests/test_variant*",
        "frontend/src/components/chess960/__tests__/*", "frontend/src/components/correspondence/__tests__/*"]),
    "social": ("Notifications, messages, feed, moderation, clubs, teams, study rooms, profiles, achievements", [
        "src/services/notifications.py", "src/services/direct_messages.py", "src/services/feed.py",
        "src/services/attachments.py", "src/services/civility.py", "src/services/moderation*.py",
        "src/services/league.py", "src/services/study_room.py", "src/services/study_materials.py",
        "src/services/club*.py", "src/services/web_push.py",
        "src/services/contact_rules.py", "src/services/ban_evasion.py", "src/services/achievements.py",
        "src/services/activity.py", "src/services/player_marks.py", "src/services/weekly_summary.py",
        "src/services/head_to_head.py",
        "src/api/social.py", "src/api/messages.py", "src/api/feed.py", "src/api/moderation.py", "src/api/clubs.py",
        "src/api/teams.py", "src/api/study.py", "src/api/push.py", "src/api/public.py",
        "frontend/src/components/social/*", "frontend/src/components/clubs/*", "frontend/src/components/study/*",
        "frontend/src/components/profile/*", "frontend/src/components/Profile.tsx",
        "frontend/src/components/Leaderboard.tsx", "frontend/src/components/PlayerMarks.tsx",
        "frontend/src/components/InviteFriend.tsx", "frontend/src/components/WeekSummaryCard.tsx",
        "frontend/src/services/social.ts", "frontend/src/services/messages.ts", "frontend/src/services/feed.ts",
        "frontend/src/services/moderation.ts", "frontend/src/services/clubs.ts", "frontend/src/services/study.ts",
        "frontend/src/services/teams.ts", "frontend/src/services/push*.ts", "frontend/src/services/profile.ts",
    ], ["tests/test_notification*", "tests/test_direct_message*", "tests/test_feed*", "tests/test_moderation*",
        "tests/test_civility*", "tests/test_club*", "tests/test_study*", "tests/test_web_push*", "tests/test_social*",
        "tests/test_league*", "tests/test_ban_evasion*", "tests/test_achievements*", "tests/test_activity*",
        "tests/test_player_marks*", "tests/test_weekly_summary*", "tests/test_public_api*",
        "frontend/src/components/social/__tests__/*", "frontend/src/components/clubs/__tests__/*",
        "frontend/src/services/__tests__/push*"]),
    "accounts": ("Sign-up, sign-in, sessions, two-factor, OAuth, mail, profile, settings, kid mode, account deletion", [
        "src/core/security.py", "src/services/auth*.py", "src/services/account*.py", "src/services/kid_*.py",
        "src/services/two_factor*.py", "src/services/google_oauth.py", "src/services/lichess_oauth.py",
        "src/services/oauth_flow.py", "src/services/registration.py",
        "src/services/password_policy.py", "src/services/username_policy.py", "src/services/known_device.py",
        "src/services/email_links.py", "src/services/turnstile.py", "src/services/legal.py",
        "src/services/onboarding.py", "src/services/mail*.py", "src/services/avatars.py",
        "src/services/player_kinds.py", "src/services/data_retention.py", "src/services/telemetry_retention.py",
        "src/api/auth.py", "src/api/account.py", "src/api/two_factor.py", "src/api/oauth.py", "src/api/profile.py",
        "src/api/signup.py", "src/api/mail.py", "src/api/deps.py",
        "frontend/src/services/http.ts", "frontend/src/services/auth*.ts", "frontend/src/services/account.ts",
        "frontend/src/services/oauth.ts", "frontend/src/services/kidMode.ts", "frontend/src/services/onboarding.ts",
        "frontend/src/services/profileSettings.ts", "frontend/src/services/guestId.ts",
        "frontend/src/services/signInRequest.ts", "frontend/src/components/auth/*",
        "frontend/src/components/AuthModal.tsx", "frontend/src/components/EmailLinkPages.tsx",
        "frontend/src/components/GuestNotice.tsx", "frontend/src/components/AvatarPicker.tsx",
        "frontend/src/components/Settings.tsx", "frontend/src/components/settings/*",
    ], ["tests/test_auth*", "tests/test_account*", "tests/test_kid*", "tests/test_two_factor*", "tests/test_google_oauth*",
        "tests/test_lichess_oauth*",
        "tests/test_profile*", "tests/test_security*", "tests/test_password*", "tests/test_username*",
        "tests/test_signup*", "tests/test_email_links*", "tests/test_turnstile*", "tests/test_legal*",
        "tests/test_onboarding*", "tests/test_mail*", "tests/test_avatars*", "tests/test_player_kinds*",
        "tests/test_data_retention*", "tests/test_telemetry_retention*", "tests/test_login*", "tests/test_token*",
        "frontend/src/services/__tests__/http*", "frontend/src/services/__tests__/auth*",
        "frontend/src/services/__tests__/onboarding*", "frontend/src/components/settings/__tests__/*"]),
    "learning": ("Library, school, course, exams, repertoire, openings, structures, miniatures, game import", [
        "src/services/library.py", "src/services/pawn_structures.py", "src/services/game_themes.py",
        "src/services/cbh_reader.py", "src/services/structure_quiz.py", "src/services/miniatures.py",
        "src/services/repertoire*.py", "src/services/course_progress.py", "src/services/mate_course.py",
        "src/services/level_exam.py", "src/services/opening*.py", "src/services/position_index.py",
        "src/services/people_stats*.py",
        "src/services/collections.py", "src/services/guess*.py", "src/services/game_import*.py",
        "src/services/pgn_normalize.py", "src/services/endgame_review*.py", "src/api/learn.py", "src/api/library.py",
        "src/api/repertoire.py",
        "src/api/guess.py", "src/api/game_import.py",
        "frontend/src/components/learn/*", "frontend/src/components/library/*", "frontend/src/components/repertoire/*",
        "frontend/src/components/guess/*", "frontend/src/components/gameImport/*", "frontend/src/components/tools/*",
        "frontend/src/components/OpeningExplorer.tsx", "frontend/src/components/ProgramsPage.tsx",
        "frontend/src/components/ChampionGames.tsx", "frontend/src/services/library.ts",
        "frontend/src/services/repertoire.ts", "frontend/src/services/guess*.ts", "frontend/src/services/gameImport.ts",
        "frontend/src/services/openingExplorer.ts", "frontend/src/services/lessonProgress.ts",
        "frontend/src/services/courseProgress.ts", "frontend/src/services/pgnExport.ts",
        "frontend/src/services/endgameReviews.ts",
    ], ["tests/test_library*", "tests/test_repertoire*", "tests/test_learn*", "tests/test_pawn_struct*",
        "tests/test_miniature*", "tests/test_structure_quiz*", "tests/test_course_progress*", "tests/test_mate_course*",
        "tests/test_level_exam*", "tests/test_opening*", "tests/test_position_index*", "tests/test_guess*",
        "tests/test_game_import*", "tests/test_pgn_normaliz*", "tests/test_endgame_review*",
        "tests/integration/test_endgame_review*", "frontend/src/components/learn/__tests__/*",
        "frontend/src/components/library/__tests__/*", "frontend/src/components/repertoire/__tests__/*",
        "frontend/src/services/__tests__/guessLevel*", "frontend/src/services/__tests__/courseProgress*"]),
    "worker": ("Background tasks: Celery queues, beat schedule, dispatch", [
        "src/worker/*", "src/services/task_dispatch.py",
    ], ["tests/test_worker*", "tests/test_task_dispatch*", "tests/test_celery*", "tests/test_beat*"]),
    "platform": ("Server platform: app assembly, settings, errors, database, models, schemas, limits, engine pool,"
                 " switches, metrics, support and beta", [
        "src/main.py", "src/serve.py", "src/core/*", "src/db/*", "src/models/*", "src/schemas/*",
        "src/api/rate_limit.py", "src/api/route_params.py", "src/api/client_errors.py", "src/api/site_status.py",
        "src/api/sitemap.py", "src/api/beta.py", "src/api/support.py", "src/services/engine_pool.py",
        "src/services/engine_info.py", "src/services/switches.py", "src/services/product_metrics.py",
        "src/services/sitemap.py", "src/services/client_content.py", "src/services/beta.py", "src/services/sponsors.py",
        "src/services/patreon.py",
    ], ["tests/test_error_codes*", "tests/test_db_*", "tests/test_route_*", "tests/test_engine_pool*",
        "tests/test_engine_info*", "tests/test_switches*", "tests/test_product_metrics*", "tests/test_sitemap*",
        "tests/test_beta*", "tests/test_sponsors*", "tests/test_patreon*", "tests/test_serve*", "tests/test_redis*",
        "tests/test_session_settings*", "tests/test_logging*", "tests/test_observability*"]),
    "client-core": ("Client core: app shell, board, viewer, navigation, shared UI, hooks, i18n, network plumbing", [
        "frontend/src/App.tsx", "frontend/src/main.tsx", "frontend/src/components/Chessboard.tsx",
        "frontend/src/components/chessboard/*", "frontend/src/components/GameViewer.tsx",
        "frontend/src/components/gameViewer/*", "frontend/src/components/ui/*", "frontend/src/components/nav/*",
        "frontend/src/components/brand/*", "frontend/src/hooks/*", "frontend/src/i18n/*", "frontend/src/config/*",
        "frontend/src/styles/*", "frontend/src/services/a11y/*", "frontend/src/services/storage*.ts",
        "frontend/src/services/failures.ts", "frontend/src/services/staleGuard.ts", "frontend/src/services/timeLimit.ts",
        "frontend/src/services/apiErrors.ts", "frontend/src/services/responseShape.ts",
    ], ["frontend/src/components/__tests__/Chessboard*", "frontend/src/components/chessboard/__tests__/*",
        "frontend/src/i18n/__tests__/*", "frontend/src/config/__tests__/*", "frontend/src/components/ui/__tests__/*",
        "frontend/src/components/nav/__tests__/*", "frontend/src/hooks/__tests__/*",
        "frontend/src/services/__tests__/storage*", "frontend/src/services/__tests__/failures*",
        "frontend/src/services/__tests__/staleGuard*", "frontend/src/services/__tests__/apiErrors*",
        "frontend/src/services/__tests__/responseShape*"]),
    "ops": ("Docker, nginx, deploy, backups, CI, migrations' environment", [
        "Dockerfile*", "docker-compose*.yml", "frontend/Dockerfile*", "frontend/nginx*.conf",
        "frontend/nginx_locations.inc", "scripts/deploy/*", "scripts/backup/*", "scripts/ci/*", ".github/workflows/*",
        "migrations/env.py", "alembic.ini", "DEPLOY.md", ".env.example",
        "src/services/data_refresh.py", "scripts/refresh_lichess_data.py",
    ], ["tests/test_deploy*", "tests/test_nginx*", "tests/test_backup*", "tests/test_ci_*",
        "tests/test_db_budget*", "tests/test_migrations*", "tests/test_data_refresh*"]),
}
# The areas that collect every source file no named area claims: name -> (title, path prefix).
OTHER_AREAS: dict[str, tuple[str, str]] = {
    "other-server": ("Every server file and script of no named area", ""),
    "other-client": ("Every client file of no named area", "frontend/"),
}


def git_lines(root: Path, *args: str) -> list[str]:
    """Output lines of a git command in the project, or [] outside a git checkout."""
    try:
        result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8",
                                check=True)
    except (OSError, subprocess.CalledProcessError):
        return []
    return result.stdout.splitlines()


def tracked_files(root: Path) -> list[str]:
    """Every tracked file (posix paths), or every file under root outside git."""
    return git_lines(root, "ls-files") or sorted(
        p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and ".git" not in p.parts)


def is_test_path(path: str) -> bool:
    """Whether a path is a test (backend tests/, client __tests__/, the client's test helpers in test/, *.test.*,
    e2e)."""
    name = path.rsplit("/", 1)[-1]
    return (path.startswith(("tests/", "frontend/e2e/")) or "/__tests__/" in path or "/test/" in path
            or ".test." in name or ".spec." in name or name.startswith("test_"))


def source_files(files: list[str]) -> list[str]:
    """The project's own code: under SOURCE_PREFIXES, with a code suffix, not a test and not lesson or catalog data."""
    return [f for f in files if f.startswith(SOURCE_PREFIXES) and f.endswith(SOURCE_SUFFIXES)
            and not is_test_path(f) and not any(part in f for part in DATA_PARTS)]


def _first_sentence(text: str) -> str:
    """The first sentence of a description, on one line, cut to SUMMARY_CHARS."""
    flat = " ".join(text.split())
    sentence = re.split(r"(?<=[.!?])\s", flat, maxsplit=1)[0]
    return sentence if len(sentence) <= SUMMARY_CHARS else sentence[:SUMMARY_CHARS - 3] + "..."


def summary_of(path: str, text: str) -> str:
    """The first sentence of a module's description: the docstring of a Python file, the leading comment of the
    others (a "--- FILE:" marker line skipped); "-" when there is none (rule 6 of CLAUDE.md wants one)."""
    if path.endswith(".py"):
        try:
            doc = ast.get_docstring(ast.parse(text))
        except SyntaxError:
            doc = None
        return _first_sentence(doc) if doc else "-"
    comment: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#!") or "--- FILE:" in stripped:
            if comment:
                break
            continue
        if stripped.startswith(("//", "/*", "*", "#")):
            body = stripped.lstrip("/*#").strip()
            if body and not body.startswith("eslint"):
                comment.append(body)
            if stripped.endswith("*/"):
                break
            continue
        break
    return _first_sentence(" ".join(comment)) if comment else "-"


def _stem(path: str) -> str:
    """The name a test refers to a module by: the file name without suffix (an index file - its folder)."""
    name = path.rsplit("/", 1)[-1].split(".")[0]
    return path.rsplit("/", 2)[-2] if name in ("index", "__init__") else name


def test_mentions(root: Path, files: list[str]) -> Counter[str]:
    """How many test files mention each word (an identifier-like token): the approximate "which tests name this
    module" of the catalogue."""
    mentions: Counter[str] = Counter()
    for test in (f for f in files if is_test_path(f) and f.endswith(SOURCE_SUFFIXES)):
        try:
            words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", (root / test).read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError):
            continue
        mentions.update(words)
    return mentions


def module_catalogue(root: Path, files: list[str], texts: dict[str, str]) -> list[str]:
    """Every source module by folder: lines, how many test files name it, and the first sentence of its description.
    A module no test names and one without a description are counted at the end."""
    mentions = test_mentions(root, files)
    out = ["MODULE CATALOGUE (lines | test files naming the module | first sentence of its description)",
           "  The test count matches the file name as a word, so it is approximate: 0 means no test names it."]
    untested, undescribed = [], []
    folder = None
    for path in source_files(files):
        text = texts.get(path, "")
        here, _, name = path.rpartition("/")
        if here != folder:
            folder = here
            out.append(f"  {folder}/")
        tests = mentions.get(_stem(path), 0)
        summary = summary_of(path, text)
        untested += [path] if tests == 0 and not path.endswith("__init__.py") else []
        undescribed += [path] if summary == "-" and not path.endswith("__init__.py") else []
        out.append(f"    {name}  {len(text.splitlines())} | {tests} | {summary}")
    out += ["", f"  Modules no test file names ({len(untested)}):"] + [f"    {p}" for p in untested]
    out += ["", f"  Modules without a description ({len(undescribed)}):"] + [f"    {p}" for p in undescribed]
    return out


def _call_name(node: ast.AST) -> str:
    """The dotted name of a call's function (router.get, Depends, mapped_column)."""
    func = node.func if isinstance(node, ast.Call) else node
    if isinstance(func, ast.Attribute):
        return f"{_call_name(func.value)}.{func.attr}"
    return func.id if isinstance(func, ast.Name) else ""


def _const(node: ast.AST | None) -> str:
    """A constant string argument, or ""."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def api_routes(texts: dict[str, str]) -> list[str]:
    """Every HTTP and WebSocket route of src/api: method, router prefix + path, the handler, and the dependencies of
    its signature (Depends(...)) - where fair play, the limits and the sign-in are or are not checked."""
    out = ["API ROUTES (file: METHOD prefix+path -> handler [dependencies]; mounted under /api/v1 by src/main.py)"]
    for path in sorted(p for p in texts if p.startswith("src/api/") and p.endswith(".py")):
        try:
            tree = ast.parse(texts[path])
        except SyntaxError:
            continue
        prefix = ""
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _call_name(node).endswith("APIRouter"):
                prefix = next((_const(k.value) for k in node.keywords if k.arg == "prefix"), "") or prefix
        rows = []
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in node.decorator_list:
                name = _call_name(decorator) if isinstance(decorator, ast.Call) else ""
                method = name.rsplit(".", 1)[-1]
                if not isinstance(decorator, ast.Call) or method not in (
                        "get", "post", "put", "patch", "delete", "websocket", "api_route"):
                    continue
                route = _const(decorator.args[0]) if decorator.args else ""
                deps = sorted({_call_name(arg.args[0]) if isinstance(arg, ast.Call) and arg.args else ""
                               for arg in [*node.args.defaults, *node.args.kw_defaults]
                               if isinstance(arg, ast.Call) and _call_name(arg) in ("Depends", "Security")} - {""})
                deps += sorted({_call_name(d.args[0]) for k in decorator.keywords if k.arg == "dependencies"
                                and isinstance(k.value, ast.List) for d in k.value.elts
                                if isinstance(d, ast.Call) and d.args})
                rows.append((node.lineno, f"    {method.upper():9} {prefix}{route} -> {node.name}"
                                          f"{' [' + ', '.join(deps) + ']' if deps else ''}"))
        if rows:
            out.append(f"  {path} ({len(rows)})")
            out += [row for _, row in sorted(rows)]
    return out


def database_tables(texts: dict[str, str]) -> list[str]:
    """The tables of src/models: name, columns, and the foreign keys (column -> table.column)."""
    out = ["DATABASE TABLES (src/models; column -> foreign key)"]
    for path in sorted(p for p in texts if p.startswith("src/models/") and p.endswith(".py")):
        try:
            tree = ast.parse(texts[path])
        except SyntaxError:
            continue
        for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
            table = next((_const(s.value) for s in cls.body if isinstance(s, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id == "__tablename__" for t in s.targets)), "")
            if not table:
                continue
            columns = []
            for statement in cls.body:
                if not (isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name)
                        and isinstance(statement.value, ast.Call)
                        and _call_name(statement.value) in ("mapped_column", "Column")):
                    continue
                fk = next((_const(arg.args[0]) for arg in ast.walk(statement.value) if isinstance(arg, ast.Call)
                           and _call_name(arg) == "ForeignKey" and arg.args), "")
                columns.append(statement.target.id + (f"->{fk}" if fk else ""))
            out.append(f"  {table} ({cls.name}, {path}): {', '.join(columns)}")
    return out


def settings_table(texts: dict[str, str]) -> list[str]:
    """The installation settings of src/core/config.py with their defaults; a secret's default is masked."""
    out = ["SETTINGS (src/core/config.py Settings: name: type = default; secrets masked)"]
    try:
        tree = ast.parse(texts.get("src/core/config.py", ""))
    except SyntaxError:
        return out
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Settings"):
        for statement in cls.body:
            if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
                name = statement.target.id
                value = "***" if SECRET_NAME_RE.search(name) and statement.value is not None else (
                    ast.unparse(statement.value)[:60] if statement.value is not None else "(required)")
                out.append(f"  {name}: {ast.unparse(statement.annotation)[:40]} = {value}")
    return out


def beat_schedule(texts: dict[str, str]) -> list[str]:
    """The periodic tasks of the Celery beat schedule (src/worker/celery_app.py): name -> task, schedule."""
    out = ["PERIODIC TASKS (Celery beat, src/worker/celery_app.py)"]
    try:
        tree = ast.parse(texts.get("src/worker/celery_app.py", ""))
    except SyntaxError:
        return out
    for keyword in (n for n in ast.walk(tree) if isinstance(n, ast.keyword) and n.arg == "beat_schedule"):
        if isinstance(keyword.value, ast.Dict):
            for key, value in zip(keyword.value.keys, keyword.value.values, strict=False):
                if key is not None:  # a **spread has no key
                    out.append(f"  {_const(key) or ast.unparse(key)}: {ast.unparse(value)[:150]}")
    return out


def coverage_floors(texts: dict[str, str]) -> list[str]:
    """The per-module coverage floors CI holds (scripts/dev/coverage_floor.py FLOORS)."""
    out = ["COVERAGE FLOORS (scripts/dev/coverage_floor.py: risk module -> minimum line coverage %)"]
    try:
        tree = ast.parse(texts.get("scripts/dev/coverage_floor.py", ""))
    except SyntaxError:
        return out
    for node in tree.body:
        if not isinstance(node, (ast.AnnAssign, ast.Assign)) or node.value is None:
            continue
        target = node.target if isinstance(node, ast.AnnAssign) else node.targets[0]
        if isinstance(target, ast.Name) and target.id == "FLOORS":
            try:
                floors = ast.literal_eval(node.value)
            except ValueError:
                continue
            out += [f"  {module}: {floor}" for module, floor in sorted(floors.items())]
    return out


def open_tasks(root: Path) -> list[str]:
    """The plan's open tasks by section (ToDo.md through project_status.parse_plan; titles are in Ukrainian)."""
    from project_status import parse_plan

    todo = root / "ToDo.md"
    if not todo.is_file():
        return ["OPEN TASKS: ToDo.md not found"]
    plan = parse_plan(todo.read_text(encoding="utf-8"))
    remaining = [t for t in plan.tasks if not t.done]
    out = [f"OPEN TASKS ({len(remaining)} of {len(plan.tasks)}; ToDo.md, titles in Ukrainian - the project's plan,"
           " not a list of known defects only)"]
    section = None
    for task in remaining:
        if task.section != section:
            section = task.section
            out.append(f"  {section}")
        out.append(f"    {task.id}: {task.title[:150]}")
    return out


def largest_files(files: list[str], texts: dict[str, str]) -> list[str]:
    """The TOP_ROWS longest source files - where single-responsibility breaks first."""
    sized = sorted(((len(texts.get(f, "").splitlines()), f) for f in source_files(files)), reverse=True)[:TOP_ROWS]
    return ["LARGEST SOURCE FILES (lines)"] + [f"  {lines:6}  {path}" for lines, path in sized]


def hotspots(root: Path, files: list[str]) -> list[str]:
    """The source files changed most often in the last HOTSPOT_COMMITS commits, and the recent fix commits - the
    places defects were found before and may be found again."""
    sources = set(source_files(files))
    churn = Counter(line for line in git_lines(root, "log", f"-n{HOTSPOT_COMMITS}", "--no-merges", "--name-only",
                                               "--format=") if line in sources)
    out = [f"CHANGE HOTSPOTS (source files changed most often in the last {HOTSPOT_COMMITS} commits)"]
    out += [f"  {count:4}  {path}" for path, count in churn.most_common(TOP_ROWS)]
    fixes = git_lines(root, "log", f"-n{RECENT_FIXES}", "--no-merges", "--format=%h %cs %s", "-E", "-i",
                      "--grep=^(fix|hotfix)")
    return out + ["", f"RECENT FIX COMMITS (last {RECENT_FIXES})"] + [f"  {line[:150]}" for line in fixes]


def risk_markers(files: list[str], texts: dict[str, str]) -> list[str]:
    """Per marker of RISK_MARKERS the total over the source files and the files with the most of them."""
    totals: Counter[str] = Counter()
    per_file: Counter[str] = Counter()
    detail: dict[str, Counter[str]] = {}
    for path in source_files(files):
        for name, pattern in RISK_MARKERS.items():
            found = len(pattern.findall(texts.get(path, "")))
            if found:
                totals[name] += found
                per_file[path] += found
                detail.setdefault(path, Counter())[name] = found
    out = ["RISK MARKERS (" + ", ".join(f"{name}: {totals[name]}" for name in RISK_MARKERS) + ")"]
    for path, count in per_file.most_common(TOP_ROWS):
        out.append(f"  {count:4}  {path}  ({', '.join(f'{k} {v}' for k, v in sorted(detail[path].items()))})")
    return out


def area_of(path: str) -> list[str]:
    """The named areas whose source or test patterns match a path."""
    return [name for name, (_, sources, tests) in AREAS.items()
            if any(fnmatch.fnmatchcase(path, pattern) for pattern in (*sources, *tests))]


def area_title(area: str) -> str:
    """The one-line title of a named or an "other" area."""
    return AREAS[area][0] if area in AREAS else OTHER_AREAS[area][0]


def area_files(files: list[str], area: str) -> tuple[list[str], list[str]]:
    """An area's source files and test files. An "other" area: every source file of no named area on its side
    (client - under frontend/, server - the rest), with the test files that name one of them."""
    if area in OTHER_AREAS:
        client = area == "other-client"
        sources = [f for f in source_files(files) if not area_of(f) and f.startswith("frontend/") == client]
        stems = {_stem(f) for f in sources}
        tests = [f for f in files if is_test_path(f) and f.startswith("frontend/") == client and not area_of(f)
                 and _stem(f).removeprefix("test_") in stems]
        return sources, tests
    _, sources, tests = AREAS[area]
    return ([f for f in files if _matches(f, sources) and not is_test_path(f)],
            [f for f in files if _matches(f, tests) and is_test_path(f)])


def _matches(path: str, patterns: list[str]) -> bool:
    """Whether a path matches one of the fnmatch patterns."""
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def areas_overview(files: list[str]) -> list[str]:
    """The areas with their file counts - what `make_snapshot.py --area <name>` gives."""
    out = ["AREA PACKS (python make_snapshot.py --area <name>; the code and tests of one subject, whole)"]
    for name in (*AREAS, *OTHER_AREAS):
        sources, tests = area_files(files, name)
        out.append(f"  {name:12} {len(sources):4} source + {len(tests):4} test files - {area_title(name)}")
    return out


def review_instructions(standard: str) -> list[str]:
    """The reviewer's task and the report's format, with the ten bug classes quoted from docs/STANDARD.md."""
    classes = re.findall(r"^\d+\. .+$", standard.split("### Daily cold audit", 1)[-1].split("####", 1)[0], re.M)[:10]
    return [
        "HOW TO REVIEW THIS PROJECT",
        "You are an independent senior reviewer. Read the parts in order: this brief, then the rules and architecture,",
        "then the code. Give a grounded, deep report in four sections:",
        "  A. WHAT EXISTS - the features by area (AREA PACKS below), how complete each is: implemented, tested,",
        "     documented. Judge from the code, the module catalogue and the tests, not from the plan.",
        "  B. WHAT IS MISSING - against docs/STANDARD.md (the standard the project holds itself to), the launch gate,",
        "     the open tasks below, and what players expect of a serious online chess site. Say what matters most first.",
        "  C. DEFECTS - each with: severity P0 (lost games, rating, data or security now) / P1 (wrong behaviour players",
        "     meet) / P2 (edge case, operability) / P3 (quality); file:line; the failure scenario (inputs and state ->",
        "     wrong result); the bug class below; the test that would catch it. Mark what you could not verify from",
        "     the text as a hypothesis, not a finding.",
        "  D. RISKS AND RECOMMENDATIONS - design weak points, missing proof (tests on real infrastructure, time as an",
        "     input), and the order you would fix things in.",
        "Evidence over impressions: quote file:line. Do not report what the open tasks already list as a new finding;",
        "say instead whether the task is right and urgent. For code not in these parts, ask for an area pack",
        "(python make_snapshot.py --area <name>) or a file by its path.",
        "",
        "THE TEN BUG CLASSES (docs/STANDARD.md, \"Daily cold audit\"):",
        *[f"  {line}" for line in classes],
    ]


def build_brief(root: Path) -> list[str]:
    """The whole review brief: the instructions, the source and its state, the status, then the inventories."""
    from project_status import build_status

    files = tracked_files(root)
    texts: dict[str, str] = {}
    for path in files:
        if path.endswith((*SOURCE_SUFFIXES, ".md")) and (root / path).is_file():
            try:
                texts[path] = (root / path).read_text(encoding="utf-8").replace("\r\n", "\n")
            except (OSError, UnicodeDecodeError):
                continue
    commit = " ".join(git_lines(root, "log", "-1", "--format=%H %cs %s"))[:140] or "unknown"
    dirty = git_lines(root, "status", "--porcelain")
    state = ["SOURCE", f"  Commit: {commit}", f"  Branch: {' '.join(git_lines(root, 'branch', '--show-current'))}",
             f"  Tracked files: {len(files)}, source modules: {len(source_files(files))}, "
             f"test files: {sum(1 for f in files if is_test_path(f))}"]
    if dirty:
        state.append(f"  WARNING: {len(dirty)} uncommitted change(s) - the parts show the working tree, not the commit:")
        state += [f"    {line}" for line in dirty[:TOP_ROWS]]
    sections = [
        review_instructions(texts.get("docs/STANDARD.md", "")), state, build_status(root).rstrip("\n").split("\n"),
        areas_overview(files), open_tasks(root), module_catalogue(root, files, texts), api_routes(texts),
        database_tables(texts), settings_table(texts), beat_schedule(texts), coverage_floors(texts),
        largest_files(files, texts), hotspots(root, files), risk_markers(files, texts),
    ]
    out: list[str] = ["REGENCE - REVIEW BRIEF", "=" * 78, ""]
    for section in sections:
        out += [*section, ""]
    return out
