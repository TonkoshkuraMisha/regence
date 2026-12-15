"""
Comparing secrets with outside values never raises (task 39.88, src/core/constant_time.py): hmac.compare_digest raised
TypeError on a non-ASCII str, so a typed code of Arabic-Indic digits was a 500. The guard keeps every other
compare_digest call out of src/, and the HTTP paths that took such input answer with their refusal.
"""

import ast
from pathlib import Path

from src.core import constant_time, totp

SRC = Path(__file__).resolve().parent.parent / "src"
ARABIC_INDIC = "١٢٣٤٥٦"


def test_any_text_compares_and_a_mismatch_is_false():
    assert constant_time.same("abc", "abc")
    assert not constant_time.same("abc", "abd")
    assert not constant_time.same("123456", ARABIC_INDIC)
    assert not constant_time.same("token", "töken") and not constant_time.same("x", "\ud800")


def test_other_scripts_digits_are_no_totp_code():
    assert totp.matching_step("JBSWY3DPEHPK3PXP", ARABIC_INDIC, 1_800_000_000) is None


def test_no_other_compare_digest_in_src():
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        if path.name == "constant_time.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            imported = isinstance(node, ast.ImportFrom) and any(alias.name == "compare_digest" for alias in node.names)
            if imported or (isinstance(node, ast.Attribute) and node.attr == "compare_digest"):
                offenders.append(f"{path.relative_to(SRC.parent)}:{node.lineno}")
    assert offenders == []
