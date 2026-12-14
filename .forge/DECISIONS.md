# Decision register - Regence (FORGE index)

> The authoritative record of the owner's decisions is `CLAUDE.md` and `docs/owner-decisions/README.md`; this table
> indexes them for FORGE sessions and adds decisions made in agent sessions. It never overrides those sources.
> Door type: **1** - irreversible or expensive (needs an ADR or an owner paper) · **2** - cheap to reverse (one row).
> Status: Accepted · Proposed · Replaced by #N · Cancelled.

| # | Date | Decision | Why (one sentence) | Door | Status | Source |
|---|---|---|---|---|---|---|
| 1 | 2026-11-17 | Development rules: SOLID, data-driven registries, DRY, docstrings everywhere, explicit error codes | the owner reviews the project through code and docs | 2 | Accepted | `CLAUDE.md` section 4 |
| 2 | 2026-11-17 | Openness: no split of players by strength; only fair play restricts entry | an open community is the product | 1 | Accepted | `CLAUDE.md` section 2, rule 7 |
| 3 | 2026-11-23 | Two languages only, English primary and Ukrainian; no Russian anywhere | product and audience choice | 1 | Accepted | `CLAUDE.md`, language policy |
| 4 | 2026-11-29 | Everything public (README, GitHub, releases) is in English; `master` released from `dev` | the outside world reads English | 2 | Accepted | `CLAUDE.md`, language policy |
| 5 | 2026-12-01 | Engineering standard for an online chess portal applies to every change | server authority, honest clock, no lost moves | 1 | Accepted | `docs/STANDARD.md` |
| 6 | 2026-12-02 | GitHub is the only shelf: paused work lives on a branch with a draft PR | the owner works from three machines | 2 | Accepted | `CLAUDE.md` section 0 |
| 7 | 2026-12-03 | Daily cold audit by a cloud routine, output only as a PR | catch defects tests do not see | 2 | Accepted | `WORKFLOW.md` section 5 |
| 8 | 2026-12-03 | Feature freeze and launch gate; risk areas need a mini-spec, failure tests and an independent review | two outside reviews found ~50 defects (PM-001) | 1 | Accepted | `CLAUDE.md` section 5 |
| 9 | 2026-12-04 | Never worse than before: visible changes compared by eye with the owner; merge only on a complete green run | quality must not drop | 2 | Accepted | `CLAUDE.md` section 5, rule 9 |
| 10 | 2026-12-06 | Production on Hetzner Cloud CPX32 (hel1) behind Cloudflare | cost and location | 1 | Accepted | `DEPLOY.md` section 0 |
| 11 | 2026-12-09 | Tools: Sentry for errors, Grafana Cloud for logs and metrics, Context7 for library docs | one place per signal | 2 | Accepted | `WORKFLOW.md` section 6 |
| 12 | 2026-12-10 | Forbid as little as possible; freeze lifted for custom tournaments (sprint 47) | limit volume, not capability | 2 | Accepted | `CLAUDE.md` section 2, rule 7 |
| 13 | 2026-12-13 | CI runs only on merge trains, the release PR and `master`; task PRs land through a train | cut Actions minutes | 2 | Accepted | PR #944, `tests/test_ci_runs_on_trains.py` |
| 14 | 2026-12-14 | FORGE project memory lives in `.forge/`, in English, and links to `CLAUDE.md` instead of copying it; `.forge/` is tracked in the repository (owner, 2026-12-14) | one source of truth, repository language policy; GitHub is the only shelf | 2 | Accepted | this file |
| 15 | 2026-12-14 | North Star metric: weekly players who finished at least one game (human or bot) | a finished game is the unit of value; players, not games, resist inflation | 2 | Accepted | owner in chat; `.forge/PROJECT.md` section 3 |
| 16 | 2026-12-14 | Availability SLO 99.5 % per month for the site and the game socket | one host without failover cannot honestly promise 99.9 % (ADR-008) | 2 | Accepted | owner in chat |
| 17 | 2026-12-14 | No permanent staging before launch; CI's production-stack job stands in for it | no real data to protect yet; a second VPS costs money and upkeep (ADR-008, TD-10) | 2 | Accepted | owner in chat |

## Decisions waiting for review
| # | Review trigger | Who watches |
|---|---|---|
| 10 | load outgrows one host: workers with the engine move to dedicated cores, then the database apart (`docs/owner-decisions/README.md`, 1.2) | owner |
| 17 | after launch, when migrations run on real volumes: a small staging VPS with anonymised data (never a copy of the real database) | owner |
