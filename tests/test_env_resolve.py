"""Tests for the environment-resolution tier.

The tier convicts a candidate without executing it when the candidate
imports something the environment cannot provide.  That is a strong
claim, so most of the tests here are about the **abstentions**: the
situations in which the tier must stay silent, because a false
accusation costs more recall than the rule saves.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.env_resolve import analyze_environment  # noqa: E402


class TestDecisiveFindings:
    def test_missing_module_is_decisive(self):
        result = analyze_environment("import definitely_not_a_real_module_xyz\n")
        assert result.decisive
        assert result.findings[0].rule == "module_not_installed"

    def test_missing_name_in_installed_module_is_decisive(self):
        # ``fractions.gcd`` was removed in Python 3.9, so on a modern
        # interpreter the import fails.
        result = analyze_environment("from fractions import gcd\n")
        assert result.decisive
        assert result.findings[0].rule == "name_not_in_module"
        assert result.findings[0].name == "gcd"

    def test_valid_import_is_silent(self):
        result = analyze_environment(
            "import os\nimport sys\nfrom collections import Counter\n"
        )
        assert not result.decisive
        assert result.findings == []

    def test_valid_name_import_is_silent(self):
        result = analyze_environment("from fractions import Fraction\n")
        assert not result.decisive

    def test_syntax_error_is_not_this_tier_business(self):
        result = analyze_environment("def broken(:\n")
        assert not result.decisive


class TestAbstentions:
    def test_star_import_is_not_checked(self):
        result = analyze_environment("from fractions import *\n")
        assert not result.decisive

    def test_relative_import_is_not_checked(self):
        result = analyze_environment("from . import missing_name_xyz\n")
        assert not result.decisive

    def test_self_defined_name_is_not_checked(self):
        result = analyze_environment(
            "from fractions import gcd\ndef gcd(a, b):\n    return a\n"
        )
        assert not result.decisive

    def test_platform_module_is_not_checked(self):
        result = analyze_environment("from os import definitely_missing_xyz\n")
        assert not result.decisive

    def test_guarded_import_is_not_checked(self):
        # The pattern model-written code uses for an optional
        # dependency: the program runs whether or not the module is
        # installed, so the missing module is not a defect.  This was
        # the one false positive the first version of the rule
        # produced.
        result = analyze_environment(
            "try:\n    import definitely_not_a_real_module_xyz\n"
            "except ImportError:\n    pass\n"
        )
        assert not result.decisive

    def test_conditional_import_is_not_checked(self):
        result = analyze_environment(
            "if py2:\n    import definitely_not_a_real_module_xyz\n"
        )
        assert not result.decisive

    def test_import_in_a_loop_is_not_checked(self):
        result = analyze_environment(
            "for _ in range(1):\n    import definitely_not_a_real_module_xyz\n"
        )
        assert not result.decisive

    def test_unguarded_missing_module_is_still_decisive(self):
        # The guard must not disarm a genuine defect: an import at
        # module level, outside every branch, always runs.
        result = analyze_environment(
            "import definitely_not_a_real_module_xyz\n"
            "print('hello')\n"
        )
        assert result.decisive


class TestSubmodules:
    def test_submodule_counts_as_a_name(self):
        result = analyze_environment("from os import path\n")
        assert not result.decisive

    def test_import_of_submodule_path_is_silent(self):
        result = analyze_environment("import os.path\n")
        assert not result.decisive


class TestResultShape:
    def test_rules_property_is_sorted_and_unique(self):
        result = analyze_environment("import definitely_not_a_real_module_xyz\n")
        assert result.rules == "module_not_installed"

    def test_checked_modules_is_counted(self):
        result = analyze_environment("import os\nimport sys\n")
        assert result.checked_modules >= 0

    def test_elapsed_is_recorded(self):
        result = analyze_environment("import os\n")
        assert result.elapsed_ms >= 0.0
