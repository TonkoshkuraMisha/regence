# Rule guards

Which mechanical check guards each rule of `CLAUDE.md` (task 43.17, cold review 08.12, section 8), and which rules
nothing checks automatically, with the reason. A rule without a guard is enforced only by review (the self-review and
the independent review of `CLAUDE.md` 4 and 5.7), so it is the first place an escaped defect comes from: when one does,
add a guard here (`CLAUDE.md` 5.8). `tests/test_rule_guards.py` fails when a rule of sections 2 and 5 is missing from
this table or when a guard named here no longer exists.

## Section 2. Hard project invariants

| Rule | Guard | Notes |
|---|---|---|
| 2.1 Two languages (en / uk) | `tests/test_language_policy.py`, `frontend/src/i18n/__tests__/catalogs.test.ts`, `tests/test_error_codes.py` | No Russian anywhere, no Cyrillic in code, catalogs with the same keys and parameters, every server code in both catalogs |
| 2.2 Fair play | `tests/test_fair_play.py` | The engine routes refuse help during a PvP game |
| 2.3 Engine budget | `tests/test_engine_budget.py` | Stockfish only through the pool |
| 2.4 Database | `.github/workflows/ci.yml` (alembic upgrade, check, downgrade, upgrade), `tests/test_migrations_expand_only.py` | One head and models equal migrations in CI; short WebSocket sessions are reviewed, not checked |
| 2.5 Content cleanliness | `tests/test_assets_licensing.py` | Every asset has a free licence and an `ATTRIBUTION.md` entry; third-party names are reviewed |
| 2.6 Descriptions | `tests/test_module_descriptions.py` | Every module has a docstring, every client file a header comment; their accuracy is reviewed |
| 2.7 Openness | not guarded | A product rule (no strength thresholds for entry): there is no single place to check; reviewed per pull request |

## Section 4. Development rules

| Rule | Guard | Notes |
|---|---|---|
| Single responsibility | not guarded | A design rule; reviewed |
| Extend with data | not guarded | A design rule; reviewed |
| Do not repeat yourself | not guarded | Reviewed; shared helpers are named in the rule |
| Comment the why and the where from | `tests/test_module_descriptions.py` | Presence only |
| No magic numbers and no dead code | not guarded | `ruff` catches unused imports and variables, not constants |
| Errors explicitly | `tests/test_no_silent_except.py`, `frontend/src/__tests__/noSilentCatch.test.ts`, `tests/test_error_codes.py` | No silent catch on either side; refusals are registered codes |
| Self-review before every pull request | `tests/test_no_blocking_hash.py`, `tests/test_alert_runbooks.py`, `tests/test_route_limits.py` | The bug classes that can be checked mechanically |
| Tests together with code | not guarded | Reviewed; CI runs every test |
| Small steps | not guarded | Reviewed |
| Security and personal data | `tests/test_account_erasure_coverage.py` | Every table that holds a player's data is erased, exported or kept with a reason |

## Section 5. Quality gates before launch

| Rule | Guard | Notes |
|---|---|---|
| 5.1 Feature freeze | not guarded | The owner's decision, by name |
| 5.2 Risk areas need a mini-spec | not guarded | The pull request text; reviewed |
| 5.3 Proof on real infrastructure | `tests/test_lock_integration_guard.py`, `tests/integration/conftest.py` | Every module that locks or relies on Redis atomicity is named by a test that runs on real PostgreSQL and Redis in CI |
| 5.4 Time is a test input | not guarded | Reviewed; clocks are injected where a lifetime is tested |
| 5.5 The client's lifecycle is tested | not guarded | Reviewed |
| 5.6 Operations are code with tests | `.github/workflows/ci.yml` (Production images smoke test), `tests/test_backup_config.py`, `tests/test_deploy_config.py` | The production stack starts, backs up and restores in CI |
| 5.7 Independent review for risk areas | not guarded | Recorded in each pull request |
| 5.8 Every escaped defect gets a guard | this table | A new guard is added here |
| 5.9 Never worse than before | `.github/workflows/ci.yml` | Merge on a complete green run; a visible change is compared by eye |
