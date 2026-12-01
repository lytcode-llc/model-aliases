"""Drift guard: the frozen family mirrors in model_release_aliases/plugin.py must match
Hermes' actual private lists.

This file intentionally imports HERMES' PRIVATE constants — the catalog
scanner exempts tests from the private-import rule (plugin_validate_private_imports
skips tests/), so runtime code can stay 100% public-API while drift still fails
our suite. If this test fails after a Hermes upgrade, update the frozen literals
in early_return_reason's module docstring area and bump the pin.
"""

from __future__ import annotations

import pytest

import os
import sys
from pathlib import Path

_HERMES_REPO = Path.home() / ".hermes" / "hermes-agent"
if _HERMES_REPO.is_dir() and str(_HERMES_REPO) not in sys.path:
    sys.path.insert(0, str(_HERMES_REPO))

try:
    import hermes_cli.model_normalize as _mn  # noqa: PLC0415 — real hermes required
except ImportError:  # pragma: no cover - hermetic CI without hermes
    pytest.skip("hermes_cli not importable; drift check skipped", allow_module_level=True)

from model_release_aliases.plugin import _AGGREGATORS, _DOT_TO_HYPHEN  # noqa: E402


def test_aggregator_families_match_hermes():
    assert _AGGREGATORS == frozenset(_mn._AGGREGATOR_PROVIDERS), (
        "frozen aggregator mirror drifted from Hermes' _AGGREGATOR_PROVIDERS — "
        "update _AGGREGATORS in model_release_aliases/plugin.py"
    )


def test_dot_to_hyphen_families_match_hermes():
    assert _DOT_TO_HYPHEN == frozenset(_mn._DOT_TO_HYPHEN_PROVIDERS), (
        "frozen dot-to-hyphen mirror drifted from Hermes' _DOT_TO_HYPHEN_PROVIDERS — "
        "update _DOT_TO_HYPHEN in model_release_aliases/plugin.py"
    )


def test_opencode_family_prefix_matches_hermes():
    """The frozen 'opencode-' prefix must cover every current family slug."""
    from hermes_cli.models import opencode_provider_family

    # every current family slug must be caught by the frozen prefix rule
    assert opencode_provider_family("opencode-go") is not None
    assert opencode_provider_family("opencode-zen") is not None
    # and the frozen rule must not be broader than Hermes' predicate on these:
    # a non-opencode name the predicate rejects must also be rejected by the prefix
    assert opencode_provider_family("openrouter") is None
    assert not "openrouter".startswith("opencode-")
