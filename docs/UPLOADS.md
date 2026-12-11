# Files from players: the gate before the first upload

Regence accepts **no files from players** today (task 49.4): an avatar is a chess piece code, an attachment in a message
or a post is a card that links to a game or a tournament (`src/services/attachments.py`), and a problem report is text.
`tests/test_no_uploads_yet.py` fails on any route that takes a file, so the first one cannot ship by accident.

A file from a player - first planned: a screenshot in a problem report (task 38.1) - brings duties the site does not
meet yet. Before the first upload route, all of this exists and is tested (task 41.3):

1. **Storage with backups.** Files outside the database, in the object storage chosen by the owner (decision P9:
   Cloudflare R2), with their own backup and a deletion that follows account erasure (`src/services/account.py`).
2. **Content check before storing.** The type by its magic bytes, not by its name or the browser's word; a size limit;
   images decoded and re-encoded server-side (a crafted file never reaches another player as it came).
3. **Metadata removed.** EXIF and every other metadata block stripped on re-encoding: a phone photo carries where and
   when it was taken - a child's location among them.
4. **No images on kid-mode accounts.** A child neither uploads an image nor is shown another player's image
   (`src/services/kid_mode.py`, the rule of every other channel).
5. **Moderation before showing.** An uploaded image is visible only to its owner until a moderator or an automatic check
   has passed it; reporting an image puts it in the moderation queue (`src/services/moderation.py`).
6. **Illegal content.** Child sexual abuse material is matched against a known-hash list where the storage or a service
   provides one; a found or reported item is removed at once, kept only as the law requires for the report, and
   reported to the competent authority (the owner names it with the controller of task 49.1); the account is closed.
   Other illegal content follows the notice-and-action path of the terms (`civil.rules.illegal`).
7. **Removal path.** A player removes their own file; a moderator removes any file, with the reason given to its owner
   (the statement of reasons of the terms); every removal is logged.

When these exist, the upload route lands together with their tests, `tests/test_no_uploads_yet.py` is replaced by a guard
that every upload route passes through them, and the privacy policy and the platform guide describe the files kept.
