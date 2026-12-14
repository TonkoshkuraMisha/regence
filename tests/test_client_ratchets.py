"""
Client code ratchets (task 43.17, process changes of the cold review): a lint rule switched off without a reason and
an `any` type are where the type checker and the hooks rule stop protecting the code. Their number may only go down -
each guard fails when the count grows above its baseline, and a new switch-off must say why after " -- ". When one is
removed, lower the baseline in the same pull request. `any` is counted in code only: comments are stripped first, so
an English sentence ("as soon as any key is pressed") is not taken for a type.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "frontend" / "src"
DISABLE = re.compile(r"(?:eslint|oxlint)-disable(?:-next-line|-line)?\b[^\n]*")
ANY = re.compile(r":\s*any\b|\bas any\b|<any>")
# Comments of a TypeScript file: /* blocks */ and // lines (a "//" after a word character or a colon is a URL, not one).
COMMENT = re.compile(r"/\*.*?\*/|(?<![\w:])//[^\n]*", re.S)

# The counts on 11.12.2026 (with train #830), lowered to the counts of 14.12.2026 (task 48.16: chess.js types and the live
# game's GameEvent replaced 35 `any`, two more matches were words in comments and the test socket helper takes `unknown`;
# every switch-off now says why, so a new one without a reason fails at once); they may only go down. The one left is
# the socket listener's argument (EventCallback in services/gameSocket.ts): typing it needs per-event listener types.
DISABLES_WITHOUT_REASON = 0
ANY_TYPES = 1


def _sources() -> list[tuple[str, str]]:
    return [(path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8"))
            for path in sorted(ROOT.rglob("*.ts*")) if path.suffix in (".ts", ".tsx") and "__tests__" not in path.parts]


def test_no_new_lint_switch_off_without_a_reason():
    unexplained = [f"{name}: {match.group(0).strip()}" for name, text in _sources() for match in DISABLE.finditer(text)
                   if " -- " not in match.group(0)]
    assert len(unexplained) <= DISABLES_WITHOUT_REASON, (
        f"{len(unexplained)} lint switch-offs without a reason (baseline {DISABLES_WITHOUT_REASON}); give the new one a"
        f" reason after ' -- ': {unexplained}")


def test_no_new_any_type():
    count = sum(len(ANY.findall(COMMENT.sub("", text))) for _, text in _sources())
    assert count <= ANY_TYPES, f"{count} uses of `any` (baseline {ANY_TYPES}): type the new one instead"


def test_any_is_counted_in_code_not_in_comments():
    source = ("// Chrome turns it on as soon as any key is pressed: any move clears them.\n"
              "/* as any word */ const link = 'https://example.org';\n"
              "function f(x: any) { return x as any; }\n")
    assert len(ANY.findall(COMMENT.sub("", source))) == 2
