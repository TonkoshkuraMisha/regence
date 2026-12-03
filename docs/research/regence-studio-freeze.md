# Regence Studio: frozen until the platform is stable

Owner decision of 02.12.2026 (docs/owner-decisions/11-unfinished-work-audit.md, decision 11.1): the course builder for
coaches and authors (the plan: docs/owner-decisions/10-regence-studio.md, sprint 37 in ToDo.md) is not built now. The
platform's existing parts come first - the launch blockers and the important gaps of that audit.

This branch, `freeze/regence-studio`, is where every piece of Studio work is kept until then:
- design notes and plans that are not owner decisions yet;
- any code written for it on any machine (push it here as commits, never into `dev`);
- the draft pull request of this branch is never merged until the owner reopens Studio.

## What keeps the architecture ready for it (do not break while it is frozen)

- **Lessons and courses are data** with a validator: `frontend/src/content/lessons/format.ts`, `validate.ts`, checked by
  the engine in `scripts/verify_lessons.py`. A new kind of step is a registry entry, not new branches of code.
- **Editorial workflow** draft -> review -> approved with versions: `LibraryAnnotation` (`src/models/library.py`).
- **Live teaching**: the shared analysis room (`src/services/study_room.py`, `src/models/study.py`) and coaching clubs
  with homework and student progress (`src/services/clubs.py`).
- **Import**: PGN and ChessBase `.cbh` (`src/services/library.py`, `cbh_reader.py`).
- **Module boundary** (the standard, section 3): Studio will be its own `content` module with a public interface, not
  reaching into the internals of games, rating or clubs.

## The one preparatory step worth doing earlier

Moving the lesson format from client files to a shared "data + validator" format on the server (task 37.0) helps the
school itself as well; it can be done without starting Studio, when its turn comes in the sprint plan.

## How to reopen

The owner says so; then this branch is rebased on `dev`, its pull request leaves draft, and sprint 37 continues from
docs/owner-decisions/10-regence-studio.md.
