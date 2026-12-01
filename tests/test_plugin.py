"""plugin v3: two-scope orchestration, naming guard, group provider ladder."""

from __future__ import annotations

import logging
import sys
import time
import types

import pytest

from model_release_aliases import plugin as plugin_mod
from model_release_aliases import state
from model_release_aliases.catalog import ProviderDescriptor
from model_release_aliases.config import AliasSpec, ConfigError, ProviderGroup, parse
from model_release_aliases.plugin import (
    TargetError,
    early_return_reason,
    register_all,
    resolve_group_provider,
    resolve_target,
)

CACHE_KEY = "targetco"


# --- helpers ---------------------------------------------------------------


def _cfg_raw_groups(**over) -> dict:
    raw = {
        "provider_alias_to_many_model_aliases": {
            "ocg-alias": {
                "provider": "opencode-go",
                "fast": {"match": ["tcl-*"]},
            },
        },
    }
    raw.update(over)
    return raw


def _desc(name="targetco", **kw):
    kw.setdefault("name", name)
    return ProviderDescriptor(**kw)


@pytest.fixture(autouse=True)
def _patch_early_return_reason_for_hermeticity(monkeypatch):
    """Hermes is not a unit-test dependency; make the naming guard a no-op."""
    monkeypatch.setattr(plugin_mod, "early_return_reason", lambda name: None)


@pytest.fixture(autouse=True)
def stub_providers(monkeypatch):
    """Stub providers package + providers.base fake."""
    registered: list = []

    def register_provider(profile):
        registered.append(profile)

    class _FakeProviderProfile:
        aliases = ()

        def __init__(self, **kw):
            self.__dict__.update(kw)

    pkg = types.ModuleType("providers")
    pkg.register_provider = register_provider
    pkg.get_provider_profile = lambda name: None
    pkg.list_providers = lambda: []
    base_mod = types.ModuleType("providers.base")
    base_mod.ProviderProfile = _FakeProviderProfile
    monkeypatch.setitem(sys.modules, "providers", pkg)
    monkeypatch.setitem(sys.modules, "providers.base", base_mod)
    return registered


@pytest.fixture
def fake_opencode_profile():
    return types.SimpleNamespace(
        name="opencode-go",
        api_mode="codex_responses",
        auth_type="api_key",
        env_vars=("OPENCODE_BASE_URL", "OPENCODE_API_KEY"),
        base_url="https://api.opencode.ai/v1",
        models_url="",
        models_dev_id="targetco",
        aliases=(),
    )


# --- early_return_reason ---------------------------------------------------


def _stub_profile(monkeypatch, name=None, aliases=()):
    """Stub providers.get_provider_profile for the public-API guard."""
    pkg = sys.modules.get("providers")
    if pkg is None:
        pkg = types.ModuleType("providers")
        monkeypatch.setitem(sys.modules, "providers", pkg)
    if name is None:
        pkg.get_provider_profile = lambda n: None
    else:
        pkg.get_provider_profile = lambda n: types.SimpleNamespace(name=name, aliases=aliases)
    return pkg


def test_early_return_reason_aggregator(monkeypatch):
    monkeypatch.setattr(plugin_mod, "_AGGREGATORS", frozenset({"openrouter"}))
    assert early_return_reason("openrouter") == "an aggregator family"


def test_early_return_reason_dot_to_hyphen(monkeypatch):
    monkeypatch.setattr(plugin_mod, "_DOT_TO_HYPHEN", frozenset({"perplexity"}))
    assert early_return_reason("perplexity") == "a dot-to-hyphen family"


def test_early_return_reason_opencode_family(monkeypatch):
    _stub_profile(monkeypatch)
    # prefix rule fires before the profile check
    assert early_return_reason("opencode-go") == "the OpenCode family"
    assert early_return_reason("opencode-fast") == "the OpenCode family"


def test_early_return_reason_neutral(monkeypatch):
    _stub_profile(monkeypatch)
    assert early_return_reason("ocg-alias") is None
    assert early_return_reason("gemini") is None


def test_early_return_reason_case_and_whitespace(monkeypatch):
    _stub_profile(monkeypatch)
    reason = early_return_reason("OCG-ALIAS")
    assert reason and "canonicaliz" in reason and "ocg-alias" in reason
    reason2 = early_return_reason(" ocg-alias ")
    assert reason2 and "ocg-alias" in reason2


def test_early_return_reason_static_generic_custom_alias(monkeypatch):
    """ollama/local/... live in the generic custom profile's own aliases tuple."""
    _stub_profile(monkeypatch, name="custom", aliases=("ollama", "local", "vllm"))
    assert "custom" in early_return_reason("local")
    assert "custom" in early_return_reason("ollama")


def test_early_return_reason_name_join_not_rejected(monkeypatch):
    """A config-driven name-join (entry named like the group) lands on the
    generic custom profile WITHOUT being in its aliases tuple — reachable."""
    _stub_profile(monkeypatch, name="custom", aliases=())
    assert early_return_reason("fw-alias") is None


def test_early_return_reason_cross_provider(monkeypatch):
    _stub_profile(monkeypatch, name="fireworks")
    reason = early_return_reason("fw")
    assert reason and "fireworks" in reason


def test_resolve_warm_cache_zero_network(tmp_path, monkeypatch, models_dev):
    """Fresh + complete cache: no models.dev fetch, no live fetch."""
    seed = state.Resolution(
        resolved={"fast": "tcl-4.1"},
        updated_at=time.time(),
        capabilities={"fast": dict(models_dev["targetco"]["models"]["tcl-4.1"])},
        real_ids=["tcl-4.1"],
    )
    state.save(tmp_path, CACHE_KEY, seed)

    def explode(*a, **k):
        raise AssertionError("network must not be touched on warm cache")

    monkeypatch.setattr(plugin_mod, "_memo_models_dev", explode)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", explode)

    cfg = parse(_cfg_raw_groups())
    alias_map = dict(cfg.groups["ocg-alias"].aliases)
    resolved, caps, rid_meta, real_ids = resolve_target(
        cfg, "targetco", _desc(), tmp_path, alias_map
    )
    assert resolved == {"fast": "tcl-4.1"}
    assert caps["fast"]["limit"]["context"] == 400000
    assert rid_meta["tcl-4.1"]["limit"]["context"] == 400000
    assert real_ids


def test_resolve_cold_saves_state_and_capabilities(tmp_path, monkeypatch, models_dev):
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    cfg = parse(_cfg_raw_groups())
    alias_map = dict(cfg.groups["ocg-alias"].aliases)
    resolved, caps, rid_meta, real_ids = resolve_target(cfg, "targetco", _desc(), tmp_path, alias_map)
    assert resolved["fast"] == "tcl-4.1"
    saved = state.load(tmp_path, CACHE_KEY)
    assert saved is not None and saved.resolved["fast"] == "tcl-4.1"
    assert saved.capabilities["fast"]["release_date"] == "2026-02-10"
    assert rid_meta["tcl-4.1"]["tool_call"] is True
    assert "tcl-4.1" in real_ids


def test_resolve_drift_logged_and_recorded(tmp_path, monkeypatch, models_dev, caplog):
    seed = state.Resolution(resolved={"fast": "tcl-3.5"}, updated_at=1.0)  # ancient -> stale
    state.save(tmp_path, CACHE_KEY, seed)
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    cfg = parse(_cfg_raw_groups())
    alias_map = dict(cfg.groups["ocg-alias"].aliases)
    with caplog.at_level(logging.WARNING, logger="model-release-aliases"):
        resolved, _c, _r, _ri = resolve_target(cfg, "targetco", _desc(), tmp_path, alias_map)
    assert resolved["fast"] == "tcl-4.1"
    assert any("tcl-3.5 -> tcl-4.1" in r.message for r in caplog.records), caplog.records
    saved = state.load(tmp_path, CACHE_KEY)
    assert saved.history and saved.history[-1]["from"] == "tcl-3.5"


def test_resolve_strict_raises_on_unresolved(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: {})
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    cfg = parse({**_cfg_raw_groups(), "strict": True})
    alias_map = dict(cfg.groups["ocg-alias"].aliases)
    with pytest.raises(TargetError, match="fast"):
        resolve_target(cfg, "targetco", _desc(), tmp_path, alias_map)


def test_resolve_tolerant_logs_error_on_unresolved(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: {})
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    cfg = parse(_cfg_raw_groups())
    alias_map = dict(cfg.groups["ocg-alias"].aliases)
    with caplog.at_level(logging.ERROR, logger="model-release-aliases"):
        resolved, _c, _r, _ri = resolve_target(cfg, "targetco", _desc(), tmp_path, alias_map)
    assert resolved == {}
    assert any("fast" in r.message and "no models" in r.message for r in caplog.records)


def test_resolve_tolerant_keeps_last_known_good_when_fetches_fail(tmp_path, monkeypatch):
    seed = state.Resolution(resolved={"fast": "tcl-4.1"}, updated_at=1.0)  # stale
    state.save(tmp_path, CACHE_KEY, seed)

    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: None)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    cfg = parse(_cfg_raw_groups())
    alias_map = dict(cfg.groups["ocg-alias"].aliases)
    resolved, _c, _r, _ri = resolve_target(cfg, "targetco", _desc(), tmp_path, alias_map)
    assert resolved == {"fast": "tcl-4.1"}  # network dead -> last known good survives


# --- register_all ----------------------------------------------------------


def _run_register_all(monkeypatch, tmp_path, raw_section, full_config=None):
    monkeypatch.setattr(plugin_mod, "_load_raw_section", lambda: (raw_section, full_config or {}))
    monkeypatch.setattr(plugin_mod, "_hermes_home", lambda: tmp_path)
    register_all()


def _custom_full(catalog_provider: str = "targetco") -> dict:
    return {
        "custom_providers": [
            {"name": "local", "api": "http://127.0.0.1:9/v1", "catalog_provider": catalog_provider}
        ]
    }


def test_register_all_registers_group_wrapped_under_target_and_group_names(
    tmp_path, monkeypatch, stub_providers, models_dev, fake_opencode_profile
):
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    pkg = sys.modules["providers"]
    pkg.get_provider_profile = lambda name: fake_opencode_profile if name == "opencode-go" else None

    _run_register_all(monkeypatch, tmp_path, _cfg_raw_groups())

    # Two wraps share the target's resolution state: the GROUP wrap (primary
    # name = the group key — resolve_provider canonicalizes aliases to the
    # profile NAME, which must dodge the early-return families) and the
    # target-name wrap (picker + real-name consumers).
    assert [p.name for p in stub_providers] == ["ocg-alias", "opencode-go"]
    group_wrap = next(p for p in stub_providers if p.name == "ocg-alias")
    target_wrap = next(p for p in stub_providers if p.name == "opencode-go")
    for p in (group_wrap, target_wrap):
        assert p.normalize_model_id("fast") == "tcl-4.1"
        assert "fast" in p.fetch_models()
    # The group name is the wrap's PRIMARY name, not an alias claim on the target.
    assert "ocg-alias" not in target_wrap.aliases


def test_register_all_custom_entry_extra_alias(tmp_path, monkeypatch, stub_providers, models_dev):
    """Name join: a group whose key equals the custom entry's name gets the
    custom:<name> claim on its wrap."""
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    raw = {"provider_alias_to_many_model_aliases": {"local": {"provider": "local", "fast": {"match": ["tcl-*"]}}}}
    _run_register_all(monkeypatch, tmp_path, raw, _custom_full())
    p = stub_providers[0]
    assert "custom:local" in p.aliases


def test_register_all_strict_registers_nothing_with_ghost_group(
    tmp_path, monkeypatch, stub_providers, models_dev
):
    """Strict failure must not partially register earlier providers."""
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    raw = {
        "strict": True,
        "provider_alias_to_many_model_aliases": {
            "ghost": {"provider": "targetco", "boo": {"match": ["no-such-model-*"]}},
        },
    }
    full = {
        "model": {"provider": "local"},
        "auxiliary": {"ghost": {"provider": "ghost"}},
        "custom_providers": [
            {"name": "local", "api": "http://127.0.0.1:9/v1", "catalog_provider": "targetco"},
        ],
    }
    with pytest.raises(RuntimeError, match="ghost|boo"):
        _run_register_all(monkeypatch, tmp_path, raw, full)
    assert stub_providers == []  # nothing registered despite 'local' resolving first


def test_register_all_config_error_fails_loudly(tmp_path, monkeypatch, stub_providers, caplog):
    """Invalid config must RAISE so Hermes surfaces the load failure (startup
    warning / `hermes plugins`) — a log-only path was invisible in the TUI."""
    with caplog.at_level(logging.ERROR, logger="model-release-aliases"):
        with pytest.raises(ConfigError, match="invalid config"):
            _run_register_all(monkeypatch, tmp_path, {"provider_alias_to_many_model_aliases": {"a": "bad"}})
    assert stub_providers == []
    assert any("invalid config" in r.message for r in caplog.records)


def test_register_all_empty_group_fails_loudly(tmp_path, monkeypatch, stub_providers):
    """The fw-alias regression: a group whose aliases are all commented out."""
    raw = {"provider_alias_to_many_model_aliases": {"fw-alias": {"provider": "accounts/fireworks/models"}}}
    with pytest.raises(ConfigError, match="fw-alias"):
        _run_register_all(monkeypatch, tmp_path, raw)
    assert stub_providers == []


def test_register_all_naming_guard_raises_before_registration(
    tmp_path, monkeypatch, stub_providers, models_dev
):
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    monkeypatch.setattr(plugin_mod, "early_return_reason", lambda name: "the OpenCode family" if name == "opencode-alias" else None)

    raw = {
        "provider_alias_to_many_model_aliases": {
            "opencode-alias": {"provider": "targetco", "fast": {"match": ["tcl-*"]}},
        },
    }
    with pytest.raises(ConfigError, match="OpenCode family"):
        _run_register_all(monkeypatch, tmp_path, raw)
    assert stub_providers == []


def test_register_all_custom_entry_alias_model_warning(
    tmp_path, monkeypatch, stub_providers, models_dev, caplog
):
    """A custom entry whose model is a known alias but unresolved on that provider logs."""
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)

    raw = {
        "provider_alias_to_many_model_aliases": {
            "work": {"provider": "work", "fast": {"match": ["tcl-*"]}},  # known alias; will not match aggco models
        },
    }
    full = {
        "custom_providers": [
            {
                "name": "work",
                "api": "http://work.example/v1",
                "catalog_provider": "aggco",
                "model": "fast",
            },
        ],
    }
    with caplog.at_level(logging.ERROR, logger="model-release-aliases"):
        _run_register_all(monkeypatch, tmp_path, raw, full)

    assert len(stub_providers) == 1
    assert any(
        "work" in r.message and "fast" in r.message and "known alias" in r.message
        for r in caplog.records
    )


def test_register_all_custom_entry_alias_model_strict_error(
    tmp_path, monkeypatch, stub_providers, models_dev
):
    raw = {
        "strict": True,
        "provider_alias_to_many_model_aliases": {
            "work": {"provider": "work", "fast": {"match": ["tcl-*"]}},
        },
    }
    full = {
        "custom_providers": [
            {
                "name": "work",
                "api": "http://work.example/v1",
                "catalog_provider": "aggco",
                "model": "fast",
            },
        ],
    }
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    with pytest.raises(RuntimeError, match="work.*fast|fast.*work"):
        _run_register_all(monkeypatch, tmp_path, raw, full)
    assert stub_providers == []


def test_register_all_custom_entry_alias_model_resolves_silently(
    tmp_path, monkeypatch, stub_providers, models_dev, caplog
):
    """The SUCCESS path of `model: <alias>`: an alias that DOES resolve on that
    provider registers silently, and the wrap resolves it at route time —
    identity mode keeps the alias as the model id and rewrites only the wire."""
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)

    raw = {
        "provider_alias_to_many_model_aliases": {
            "work": {"provider": "work", "fast": {"match": ["vendor/fast-*"]}},
        },
    }
    full = {
        "custom_providers": [
            {
                "name": "work",
                "api": "http://work.example/v1",
                "catalog_provider": "aggco",
                "model": "fast",
            },
        ],
    }
    with caplog.at_level(logging.ERROR, logger="model-release-aliases"):
        _run_register_all(monkeypatch, tmp_path, raw, full)

    assert len(stub_providers) == 1
    assert not any(
        "fast" in r.message and "known alias" in r.message for r in caplog.records
    ), "a resolving alias must register without the unmatched-alias report"

    prof = stub_providers[0]
    # resolution: newest match wins (vendor/fast-2, released 2026-01-15)
    assert prof._resolved_lower["fast"] == "vendor/fast-2"
    # identity mode (chat_completions entry): normalize passes the alias through
    assert prof.normalize_model_id("fast") is None
    # …and the shadowed extras send the RESOLVED id on the wire
    _, top = prof.build_api_kwargs_extras(model="fast")
    assert top.get("model") == "vendor/fast-2"


def test_register_all_custom_entry_alias_default_model_warning(
    tmp_path, monkeypatch, stub_providers, models_dev, caplog
):
    """default_model carries the same contract as model: a known alias that is
    unresolved on that provider is reported at registration."""
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)

    raw = {
        "provider_alias_to_many_model_aliases": {
            "work": {"provider": "work", "fast": {"match": ["tcl-*"]}},  # no tcl-* on aggco
        },
    }
    full = {
        "custom_providers": [
            {
                "name": "work",
                "api": "http://work.example/v1",
                "catalog_provider": "aggco",
                "default_model": "fast",
            },
        ],
    }
    with caplog.at_level(logging.ERROR, logger="model-release-aliases"):
        _run_register_all(monkeypatch, tmp_path, raw, full)

    assert len(stub_providers) == 1
    assert any(
        "work" in r.message and "fast" in r.message and "known alias" in r.message
        for r in caplog.records
    )


def test_register_all_custom_entry_alias_default_model_strict_error(
    tmp_path, monkeypatch, stub_providers, models_dev
):
    raw = {
        "strict": True,
        "provider_alias_to_many_model_aliases": {
            "work": {"provider": "work", "fast": {"match": ["tcl-*"]}},
        },
    }
    full = {
        "custom_providers": [
            {
                "name": "work",
                "api": "http://work.example/v1",
                "catalog_provider": "aggco",
                "default_model": "fast",
            },
        ],
    }
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    with pytest.raises(RuntimeError, match="work.*fast|fast.*work"):
        _run_register_all(monkeypatch, tmp_path, raw, full)
    assert stub_providers == []


def test_register_all_custom_entry_alias_default_model_resolves_silently(
    tmp_path, monkeypatch, stub_providers, models_dev, caplog
):
    """The SUCCESS path of `default_model: <alias>`: a resolving alias registers
    silently and resolves through the wrap, identical to `model`."""
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)

    raw = {
        "provider_alias_to_many_model_aliases": {
            "work": {"provider": "work", "fast": {"match": ["vendor/fast-*"]}},
        },
    }
    full = {
        "custom_providers": [
            {
                "name": "work",
                "api": "http://work.example/v1",
                "catalog_provider": "aggco",
                "default_model": "fast",
            },
        ],
    }
    with caplog.at_level(logging.ERROR, logger="model-release-aliases"):
        _run_register_all(monkeypatch, tmp_path, raw, full)

    assert len(stub_providers) == 1
    assert not any(
        "fast" in r.message and "known alias" in r.message for r in caplog.records
    ), "a resolving alias in default_model must register without the report"

    prof = stub_providers[0]
    assert prof._resolved_lower["fast"] == "vendor/fast-2"
    assert prof.normalize_model_id("fast") is None  # identity: alias stays the id
    _, top = prof.build_api_kwargs_extras(model="fast")
    assert top.get("model") == "vendor/fast-2"  # wire gets the resolved id


def test_ladder_default_model_field(
    tmp_path, monkeypatch, stub_providers, models_dev
):
    """Ladder step (c) reads `default_model` too: a prefix equal to the entry's
    default_model slug finds the target — otherwise strict mode raises the
    'matches no bundled provider and no custom_providers entry' error."""
    raw = {
        "strict": True,
        "provider_alias_to_many_model_aliases": {
            "grp": {"provider": "gptx", "m": {"match": ["vendor/fast-*"]}},
        },
    }
    # group key "grp" != entry name "myentry" -> no name-join; prefix "gptx"
    # equals the default_model slug -> step (c) must match it. The alias
    # resolves (aggco catalog), so the only way this raises is the ladder
    # missing the field: 'slug prefix ... matches no bundled provider...'.
    full = {
        "custom_providers": [
            {"name": "myentry", "api": "https://x/v1", "catalog_provider": "aggco",
             "default_model": "gptx"},
        ],
    }
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    _run_register_all(monkeypatch, tmp_path, raw, full)  # would raise if step (c) ignored the field
    # group-key wrap + target-name wrap (they differ here: grp != myentry)
    assert {p.name for p in stub_providers} == {"grp", "myentry"}


def test_early_return_reason_canonicalization(monkeypatch):
    """Case canonicalization: resolve_provider strips+lowers before lookup."""
    _stub_profile(monkeypatch)
    reason = early_return_reason("OCG-Alias")
    assert reason is not None
    assert "canonicaliz" in reason
    assert "ocg-alias" in reason


def test_group_key_collision_with_bundled_provider_rejected(tmp_path, monkeypatch, stub_providers):
    """A group key that IS a bundled provider name would shadow the real
    profile — the guard rejects it before any registration."""
    fake = types.SimpleNamespace(
        name="gemini", api_mode="chat_completions", supports_vision=False,
        auth_type="api_key", env_vars=(), base_url="https://x/v1", models_url="", models_dev_id="",
    )
    _stub_profile(monkeypatch)  # installs the providers stub first
    pkg = sys.modules["providers"]
    pkg.get_provider_profile = lambda name: fake if name == "gemini" else None
    raw = {"provider_alias_to_many_model_aliases": {"gemini": {"provider": "gemini", "m": {"match": ["m*"]}}}}
    with pytest.raises(ConfigError, match="shadow"):
        _run_register_all(monkeypatch, tmp_path, raw, {})
    assert stub_providers == []


def test_ladder_prefix_boundary(tmp_path, monkeypatch, stub_providers, caplog):
    """Ladder (c) must not match 'gptx-9b' for prefix 'gpt' (boundary = '/' or exact).
    The entry itself is still wrapped — custom_providers entries are wrapped
    regardless of groups."""
    raw = {"provider_alias_to_many_model_aliases": {"pfx": {"provider": "gpt", "m": {"match": ["gpt*"]}}}}
    full = {"custom_providers": [{"name": "gptx", "api": "https://x/v1", "model": "gptx-9b"}]}
    _stub_profile(monkeypatch)
    _run_register_all(monkeypatch, tmp_path, raw, full)
    # No global sweep anymore: the entry is only wrapped via a group, and the
    # group failed the boundary rule -> nothing registered.
    assert stub_providers == []
    assert any("slug prefix 'gpt'" in r.message for r in caplog.records), caplog.records


def test_register_all_no_config_registers_hidden_fallback(tmp_path, monkeypatch, stub_providers, caplog):
    """No model_release_aliases section: register ONE inert hidden profile (catalog
    capability-probe contract) and warn why nothing resolves."""
    with caplog.at_level(logging.WARNING, logger="model-release-aliases"):
        _run_register_all(monkeypatch, tmp_path, {})
    assert len(stub_providers) == 1
    p = stub_providers[0]
    assert p.name == "model-release-aliases"
    assert getattr(p, "hidden", False) is True
    assert getattr(p, "supports_model_listing", True) is False
    assert any("model_release_aliases" in r.message for r in caplog.records)


# --- native model_aliases: composition ---------------------------------------


def test_native_alias_composition_resolves_silently(
    tmp_path, monkeypatch, stub_providers, models_dev, caplog
):
    """A Hermes-native model_aliases entry pointing at our group with a slug
    that resolves: the composition works, registration is silent."""
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)

    raw = {
        "provider_alias_to_many_model_aliases": {
            "work": {"provider": "work", "fast": {"match": ["vendor/fast-*"]}},
        },
    }
    full = {
        "custom_providers": [
            {"name": "work", "api": "http://work.example/v1", "catalog_provider": "aggco"},
        ],
        "model_aliases": {"glmish": {"model": "fast", "provider": "work"}},
    }
    with caplog.at_level(logging.ERROR, logger="model-release-aliases"):
        _run_register_all(monkeypatch, tmp_path, raw, full)

    assert len(stub_providers) == 1
    assert not any(
        "native alias" in r.message for r in caplog.records
    ), "a resolving native-alias composition must register silently"


def test_native_alias_composition_unmatched_reports(
    tmp_path, monkeypatch, stub_providers, models_dev, caplog
):
    """A native entry whose slug is a known alias that matches nothing on that
    group is reported — the same policy as a custom entry's model."""
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)

    raw = {
        "provider_alias_to_many_model_aliases": {
            "work": {"provider": "work", "fast": {"match": ["tcl-*"]}},  # no tcl-* on aggco
        },
    }
    full = {
        "custom_providers": [
            {"name": "work", "api": "http://work.example/v1", "catalog_provider": "aggco"},
        ],
        "model_aliases": {"glmish": {"model": "fast", "provider": "work"}},
    }
    with caplog.at_level(logging.ERROR, logger="model-release-aliases"):
        _run_register_all(monkeypatch, tmp_path, raw, full)

    assert len(stub_providers) == 1
    assert any(
        "glmish" in r.message and "fast" in r.message and "native alias" in r.message
        for r in caplog.records
    ), [r.message for r in caplog.records]


def test_native_alias_composition_strict_error(
    tmp_path, monkeypatch, stub_providers, models_dev
):
    """Under strict, an unmatched composition fails the load. Resolution of the
    group's alias raises first (naming provider and alias), before the
    composition-specific message is reached — nothing registers either way."""
    raw = {
        "strict": True,
        "provider_alias_to_many_model_aliases": {
            "work": {"provider": "work", "fast": {"match": ["tcl-*"]}},
        },
    }
    full = {
        "custom_providers": [
            {"name": "work", "api": "http://work.example/v1", "catalog_provider": "aggco"},
        ],
        "model_aliases": {"glmish": {"model": "fast", "provider": "work"}},
    }
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)
    with pytest.raises(RuntimeError, match=r"'fast'.*matched no models"):
        _run_register_all(monkeypatch, tmp_path, raw, full)
    assert stub_providers == []


def test_native_alias_foreign_provider_untouched(
    tmp_path, monkeypatch, stub_providers, models_dev, caplog
):
    """Native entries naming a provider that is NOT one of our groups are
    Hermes' business — never validated, never required to exist."""
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)

    raw = {
        "provider_alias_to_many_model_aliases": {
            "work": {"provider": "work", "fast": {"match": ["tcl-*"]}},
        },
    }
    full = {
        "custom_providers": [
            {"name": "work", "api": "http://work.example/v1", "catalog_provider": "aggco"},
        ],
        "model_aliases": {"fav": {"model": "claude-sonnet-4.6", "provider": "anthropic"}},
    }
    with caplog.at_level(logging.ERROR, logger="model-release-aliases"):
        _run_register_all(monkeypatch, tmp_path, raw, full)

    assert len(stub_providers) == 1
    assert not any("native alias" in r.message for r in caplog.records)


def test_native_alias_concrete_id_on_group_ignored(
    tmp_path, monkeypatch, stub_providers, models_dev, caplog
):
    """A native entry pinning a concrete model id on our provider is a
    deliberate user choice — not a known alias, so nothing to validate."""
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)

    raw = {
        "provider_alias_to_many_model_aliases": {
            "work": {"provider": "work", "fast": {"match": ["vendor/fast-*"]}},
        },
    }
    full = {
        "custom_providers": [
            {"name": "work", "api": "http://work.example/v1", "catalog_provider": "aggco"},
        ],
        "model_aliases": {"pinned": {"model": "tcl-9.9-not-a-model", "provider": "work"}},
    }
    with caplog.at_level(logging.ERROR, logger="model-release-aliases"):
        _run_register_all(monkeypatch, tmp_path, raw, full)

    assert len(stub_providers) == 1
    assert not any("native alias" in r.message for r in caplog.records)


def test_native_alias_short_form_validated(
    tmp_path, monkeypatch, stub_providers, models_dev, caplog
):
    """The model.aliases.<name>: provider/model short form is validated the
    same way as the full model_aliases: mapping."""
    monkeypatch.setattr(plugin_mod, "_memo_models_dev", lambda: models_dev)
    monkeypatch.setattr(plugin_mod, "fetch_live_ids", lambda desc, timeout=3.0: None)

    raw = {
        "provider_alias_to_many_model_aliases": {
            "work": {"provider": "work", "fast": {"match": ["tcl-*"]}},  # unmatched
        },
    }
    full = {
        "custom_providers": [
            {"name": "work", "api": "http://work.example/v1", "catalog_provider": "aggco"},
        ],
        "model": {"aliases": {"short": "work/fast"}},
    }
    with caplog.at_level(logging.ERROR, logger="model-release-aliases"):
        _run_register_all(monkeypatch, tmp_path, raw, full)

    assert len(stub_providers) == 1
    assert any(
        "short" in r.message and "native alias" in r.message for r in caplog.records
    ), [r.message for r in caplog.records]
