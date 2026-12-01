# model-aliases

Floating model aliases for Hermes. Inspired by opencode-model-aliases.

Declare a stable model id once (`glm-latest`) in config.yaml and the plugin resolves it to the newest matching provider model. When
the provider ships a newer release, no config edits needed.

## Contents

- [How to configure](#how-to-configure)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Install](#install)
- [What this plugin does that you should know before installing](#what-this-plugin-does-that-you-should-know-before-installing)
- [Configuration reference](#configuration-reference)
- [First 5 minutes](#setup)
- [Support matrix](#support-matrix)
- [Troubleshooting](#troubleshooting)
- [Cache and drift](#cache-and-drift)
- [Failure policy](#failure-policy)
- [Contributing](#contributing)
- [License](#license)

## How to configure

- One property under `model_aliases` in `~/.hermes/config.yaml`: each prop in `provider_alias_to_many_model_aliases` targets one provider and holds that provider's model aliases.
- The provider prop name under `provider_alias_to_many_model_aliases` is then assigned to any provider prop that has a sibling prop you want to assign a model alias to.
- Example:
```yaml
model:
  default: mimo-pro-latest
  provider: ocg-alias
  base_url: https://opencode.ai/zen/go/v1
  api_mode: chat_completions
model_aliases:
  provider_alias_to_many_model_aliases:
    ocg-alias:
      provider: opencode-go
      mimo-pro-latest:
        match: ["mimo-*-pro"]
```
    
## How it works

Asterisk is a wildcard match. So, `mimo-*-pro` matches mimo-V2.6-pro or a later version. The primary logic is in `model_aliases/resolver.py`:

```python
survivors.sort(
    key=lambda c: (c.release_date or "", natural_key(c.id), c.id),
    reverse=True,
)
return survivors[0].id
```

| Tier | Key | Decides |
|---|---|---|
| 1 (primary) | `release_date` DESC | Newest release wins. ISO dates from models.dev; **undated candidates get `""` → sink to the bottom** |
| 2 (tiebreak) | `natural_key(id)` DESC | When dates are equal/absent: digit runs compare **numerically**, text runs lexically — `glm-4.7` > `glm-4.6` > `glm-4` (tagged parts so mixed types never raise) |
| 3 (final) | `id` DESC | Lexicographic, for identical natural keys (`tcl-4` vs `tcl-04` at the same date) |

## Requirements

- No third-party dependencies to install.

## Install

Run `hermes plugins install lytcode-llc/model-aliases`

## What this plugin does that you should know before installing

- **Network calls**: on first resolution, when a cached resolution goes stale, and **whenever the `/model` picker forces a refresh** (it re-resolves live even with a fresh cache), the plugin fetches the [models.dev](https://models.dev) catalog (a third-party service) and each configured target's `GET /models` endpoint, sending the provider's API key from the environment as a `Bearer` header. Startup fetches are bounded and concurrent, inside Hermes' plugin-load budget. No network runs at plugin load when no `model_aliases:` section is configured.
- **Reads**: `~/.hermes/config.yaml` (your model configuration) and the API key named by the target's `key_env`.
- **Writes**: resolution state and last-known-good metadata under `~/.hermes/cache/model-aliases/` (one file per provider; resolved ids, capability metadata, drift history). Nothing is written outside the plugin's own cache directory.
- **No** telemetry, usage reporting, shell commands, background processes, or stored credentials (the key is read per fetch and never persisted).

## Configuration reference

Everything lives under the `model_aliases:` key in `~/.hermes/config.yaml`. Edit the
file directly: `hermes config set` does not know this section and warns about
unrecognized keys.

```yaml
model_aliases:
  strict: false         # true: fail the plugin load instead of degrading
  debug: false          # log every resolution
  refresh_seconds: 3600 # how long a cached resolution is trusted

  provider_alias_to_many_model_aliases:
    ocg-alias:                    # the provider alias you write in your config
      provider: opencode-go       # reserved: the target's model-slug prefix
      glm-latest:                 # a model alias, a direct sibling of `provider`
        match: ["glm-*"]
        exclude: ["*-preview"]    # optional ex: to filter out model preview releases
        filter:					  # additional optional filters
          minContext: 128000	  # minimum context window size, valuable for ensuring new releases during long agent runs keep a consistent context size
          minAge: 48h             # '<n>h' or '<n>d' (if you want a more stable release)
          capabilities:
            tools: true
            input: [text, image]  # every listed modality must be present
            output: [text]

```

A ready-to-paste block is in [`examples/hermes-config.yaml`](examples/hermes-config.yaml).

### Top-level keys

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `provider_alias_to_many_model_aliases` | mapping | `{}` | Developer-named provider-alias groups. |
| `strict` | boolean | `false` | Turn any resolution failure into a plugin load failure. |
| `debug` | boolean | `false` | Log each resolution and the list of registered providers. |
| `refresh_seconds` | positive integer | `3600` | Age at which a cached resolution is considered stale. |

Any other top-level key is rejected with the offending key path in the message, so a
typo is logged at load and skips registration instead of being ignored.

### `provider_alias_to_many_model_aliases`

A mapping of group key to group body.

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| *group key* | string | yes | The provider alias you choose. Avoid the names listed in [provider alias names to avoid](#provider-alias-names-to-avoid). |
| `provider` | string | yes | The model-slug prefix identifying the target provider. Resolved through the [slug-prefix ladder](#the-slug-prefix-ladder). |
| *alias slug* | mapping | at least one | An alias spec, as a direct sibling of `provider`. |

A group must declare at least one model alias. `provider` is reserved: it is never
read as an alias.

### The slug-prefix ladder

A group's `provider` value is the model-slug prefix identifying the target provider.
It is resolved against the config in this order:

1. **Name join** — a `custom_providers` entry whose `name` equals the group key. The
   entry *is* the alias; its slug prefix is not consulted.
2. **Bundled provider** — a provider shipped with Hermes whose name equals the prefix
   (`opencode-go`, `fireworks`, `gemini`, …).
3. **Entry slug prefix** — a custom entry whose `model` (or `default_model`) slug starts
   with the prefix. The prefix must end the slug or be followed by `/`, so `gpt` never
   matches `gptx-9b`. If several entries match, the first is used and a warning is logged.
4. **No match** — the group fails to register with
   `slug prefix '…' matches no bundled provider and no custom_providers entry`.

### `alias`

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `match` | string or list of strings | yes | Glob patterns the candidate id must match. |
| `exclude` | string or list of strings | no | Glob patterns that disqualify a candidate. Wins over `match`. |
| `filter.minContext` | positive integer | no | Minimum context window. |
| `filter.minAge` | `'<n>h'` or `'<n>d'` | no | Minimum age of the release. |
| `filter.capabilities.tools` | boolean | no | Required tool-calling support. |
| `filter.capabilities.input` | string or list of strings | no | Required input modalities. |
| `filter.capabilities.output` | string or list of strings | no | Required output modalities. |

Alias lookup is case-insensitive: `normalize_model_id("GLM-LATEST")` resolves the same
as `glm-latest`.

```yaml
model_aliases:
  provider_alias_to_many_model_aliases:
    fw-alias:
      provider: fw-alias          # the name join: the entry IS the alias
      kimi-code-latest:
        match: ["kimi-*-code"]

custom_providers:
  - name: fw-alias
    api: https://api.fireworks.ai/inference/v1
    key_env: FIREWORKS_API_KEY
    catalog_provider: fireworks
    model: kimi-code-latest       # an alias slug, resolved through the wrap
```

The `provider` value is still required (the parser rejects a group without it), but in
the name-join case the entry's name decides the target and the prefix is not consulted.

**Alias slugs as a custom entry's model.** `model` and `default_model` may hold an
alias slug. The slug is resolved through the wrap when the route runs, and it is
validated eagerly at registration: a known alias that resolves to nothing on that
provider is reported.

```
model-aliases: custom provider 'fw-alias': model 'kimi-code-latest' is a known alias but matched no models on this provider (check match globs against the catalog)
```

Under `strict: true` that report fails the load instead of logging.

A custom entry claims the profile name `custom:<name>` as well, because Hermes'
generic `custom` profile declares bare-name aliases (`ollama`, `local`, `vllm`) that
would otherwise intercept the lookup.

## Setup

**1. Add the config.** Edit `~/.hermes/config.yaml`:

```yaml
model_aliases:
  debug: true
  provider_alias_to_many_model_aliases:
    ocg-alias:
      provider: opencode-go
      glm-latest:
        match: ["glm-*"]
        exclude: ["*-preview"]
model:
  provider: ocg-alias
  default: glm-latest
```

The provider child property under the alias key (org-alias) is the prefix of the model string. The model name alias (glm-latest) is the model ID alias.

**2. Restart Hermes.** The config is read at plugin import.

**3. Check the resolution.** With `debug: true` the plugin logs what it resolved and what it registered:

```
model-aliases: opencode-go resolved {'glm-latest': 'glm-5.3-flash'}
model-aliases: registered ['opencode-go']
```

**4. Use it.** 
In a session, `/model` shows the provider's real model ids and the alias ids.

**5. When the provider ships a new release.** The next startup re-resolves and the alias moves with it. When the winner changes, the plugin logs one drift line:

```
model-aliases: opencode-go/glm-latest: glm-5.2 -> glm-5.3-flash (detected 2026-11-24T09:14:22)
```

The drift is also recorded in the cache file, see [Cache and drift](#cache-and-drift).

## Support matrix

Where an alias id can be used in config.yaml:

| Config surface | Resolves | Notes |
| --- | --- | --- |
| `model.default` | yes | Normalized at agent init. On the early-return families it needs the group name. |
| `auxiliary.<task>.model`, including `vision` | yes | The auxiliary builder normalizes the model for the task's provider. |
| `fallback_providers[].model` | yes | Normalized per fallback entry. |
| `/model` picker | yes | The picker lists real ids plus alias ids. |
| `delegation.model` | yes | Delegated children normalize the same way. |
| `custom_providers[].model` | yes | Custom entries are wrapped like bundled providers, so their default model id is normalized too, and an alias slug is resolved through the wrap. |
| `x_search.model` | no | The x_search tool calls xAI directly with the literal id, outside the provider profile seam. Use a concrete xAI model id there. |

### Several providers don't normalize model ID's

The plugin always answers on the provider profile: on every provider it wraps,
`normalize_model_id()` returns the resolved id and `fetch_models()` lists the real ids plus the alias ids.

Hermes' generic normalization, `normalize_model_for_provider()`, asks that profile for
most providers, but a few families return before they do:

| Providers | What `normalize_model_for_provider()` returns |
| --- | --- |
| `openrouter`, `nous`, `ai-gateway`, `kilocode` | The vendor-prefixed id (`z-ai/glm-latest`). |
| `opencode-go`, `opencode-zen` | The name unchanged. (A custom provider whose name starts with a family slug, e.g. `opencode-go-bridge`, early-returns the same way.) |
| `anthropic` | The name with dots replaced by hyphens. |

#### Provider alias names to avoid

These provider names won’t resolve because Hermes’ doesn’t resolve them using the same logic as other providers:

| Don't use | Because |
| --- | --- |
| `opencode-go`, `opencode-zen`, `opencode-*` | the OpenCode family is skipped |
| `openrouter`, `nous`, `ai-gateway`, `kilocode` | the aggregator families are skipped |
| `anthropic` | dots become hyphens — the name is rewritten |
| `local`, `ollama`, `vllm` | rewritten to `custom` |
| `fw`, `claude`, `google`, `kilo` | rewritten to `fireworks`, `anthropic`, `gemini`, `kilocode` |

A group name that is rejected fails the load in both tolerant and strict mode, and the error message names the reason.

### Live example

A real configuration uses the group `ocg-alias` over the `opencode-go` provider:

```yaml
model_aliases:
  provider_alias_to_many_model_aliases:
    ocg-alias:
      provider: opencode-go
      glm-flash-latest:
        match: ["glm-*-flash"]
      kimi-code-latest:
        match: ["kimi-*-code"]
      mimo-pro-latest:
        match: ["mimo-*-pro"]
```
## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `model-aliases: provider alias 'opencode-go-fast': this name falls into the OpenCode family, whose normalization never consults provider profiles. Rename it (e.g. a name that does not start with a family slug).` | The group name falls into one of the guarded mechanisms: an early-return family, or provider-alias canonicalization. | Rename the group. The message names the family, so the fix is unambiguous. See [provider alias names to avoid](#provider-alias-names-to-avoid). |
| `model-aliases: provider alias 'ocg-alias': slug prefix 'opencode-go' matches no bundled provider and no custom_providers entry` | The group's `provider` prefix matches nothing. | Fix the prefix, or join the group to a `custom_providers` entry by name. See [the slug-prefix ladder](#the-slug-prefix-ladder). |
| `model-aliases: provider 'opencode-go': alias(es) 'glm-latest' matched no models (check match globs against the catalog)` | No candidate matched `match`, or every candidate was excluded or filtered out. | Turn on `debug: true` and check the resolved map. Widen `match`, drop an over-strict `exclude`, or relax `filter` (unknown context or tool support fails a requirement). |
| `model-aliases: alias 'glm-latest' matched no models on 'opencode-go'` | The alias is known but resolved to nothing on this provider. Logged once per (provider, alias) pair, the first time the alias is looked up there. | Same as above: the glob matches nothing this provider serves. |
| `model-aliases: invalid config: provider_alias_to_many_model_aliases.<group>: group must declare at least one model alias` | The group's aliases are all missing or commented out — an empty group is a config error. The whole `model_aliases` section is rejected, so **no** aliases register (the banner still shows your default; the first prompt falls back). | Add at least one alias to the group (or delete the group), then restart the gateway. Config errors now fail the plugin load, so Hermes shows a startup warning and lists the failure under `hermes plugins`. |
| HTTP 404 `Model not found` on a resolved id (the TUI error names your alias, not the wire id) | Some endpoints list non-model ids in `/models` — e.g. Fireworks `accounts/fireworks/routers/…` — which look like candidates but 404 on chat completions. Resolution picked one. | Add an `exclude` to the alias (e.g. `"*/routers/*"`), set `catalog_provider` on the custom entry so models.dev dates apply, clear the stale cache (`~/.hermes/cache/model-aliases/<target>.json`), restart. Check `agent.log` for the actual `model=` on the failing call — the TUI message labels failures with the session model. |
| `hermes_cli.runtime_provider: Primary provider auth failed (Unknown provider '<group>'). Falling back to ...` | The **running gateway process** predates the plugin/config change: Hermes discovers model-provider plugins once per process and never re-imports them, so a long-lived gateway holds the old registration. A new chat session reuses that same process — launching one does not reload plugins. | Restart the gateway process, then start a new session. (After plugin or `model_aliases:` edits, always restart the gateway — not just the chat.) |
| `model-aliases: custom provider 'fw-alias': model 'kimi-code-latest' is a known alias but matched no models on this provider (check match globs against the catalog)` | A custom entry's `model` or `default_model` holds a known alias that resolves to nothing there. | Widen the alias's `match`, or point the entry at a concrete id. |
| The alias resolves but the agent reports an unknown model | The resolved id is not served by the provider, for example a catalog entry the endpoint does not implement. | Narrow `match` to the ids the endpoint really serves, or point `catalog_provider` at the right models.dev entry. |
| The alias points at an old model after the provider released a new one | The cached resolution is younger than `refresh_seconds`. | Lower `refresh_seconds`, delete `~/.hermes/cache/model-aliases/opencode-go.json`, or open the `/model` picker, which forces a live refresh. |
| Plugin does not load and Hermes reports an import error | `strict: true` and something failed: an unknown provider, an unresolvable alias, or a custom entry whose model alias resolved to nothing. | Read the message, it names the provider and the alias. Fix the cause, or set `strict: false` to degrade instead. |
| `model-aliases: invalid config: <path>: <message>` | A typo or a wrong type in the `model_aliases:` section. | Fix the key path named in the message. Nothing is registered until it is valid. |
| `unknown provider 'x' (not bundled, not under custom_providers/providers:)` | The provider name is neither a bundled provider nor a block under `custom_providers:` or `providers:`. | Add the block with an endpoint and reference it by that name, or point a group at it. |
| The provider receives the alias id itself (`glm-latest`) instead of the resolved model | The provider family returns before Hermes asks the provider profile (aggregators, `opencode-*`, `anthropic`). | Use the group name in that block (`provider: ocg-alias`), or pick the alias in `/model`. See [Several providers don't normalize model ID's](#several-providers-dont-normalize-model-ids). |
| The new alias is ignored | The config is read at plugin import only. | Restart Hermes after editing `model_aliases:`. |
| `hermes doctor` does not show the provider as configured | The provider exposes no key env var (`key_env` unset, or the bundled provider has no non-URL env var). | Set `key_env` on the provider block. The wrapper carries the provider's own credential env var into the wrapped profile, so nothing else changes. |

## Cache and drift

The plugin writes one JSON file per **target provider** under
`$HERMES_HOME/cache/model-aliases/` (`~/.hermes/cache/model-aliases/` by default),
named after the target, for example `opencode-go.json`:

```json
{
  "version": 1,
  "updated_at": 1764000000.0,
  "resolved": {
    "glm-latest": "glm-5.3-flash"
  },
  "history": [
    {"alias": "glm-latest", "from": "glm-5.2", "to": "glm-5.3-flash", "at": 1763990000.0}
  ],
  "capabilities": {
    "glm-latest": {"id": "glm-5.3-flash", "release_date": "2026-08-26", "limit": {"context": 1000000}}
  },
  "real_ids": ["glm-5.2", "glm-5.3-flash"]
}
```

- `resolved` is the current alias to model id mapping for that target.
- `history` is the drift log, oldest first, capped at 20 entries.
- `capabilities` caches the models.dev entry of each resolved model, so warm starts keep
  picker badges and routing metadata without a network call.
- `real_ids` is the provider's real model id list, used to populate the picker.
- `updated_at` is the epoch timestamp of the last resolution and drives the
  `refresh_seconds` check.
- A file with an unexpected `version` or malformed JSON is treated as "no cache", so the
  next start resolves from scratch.

**Warm cache.** A cached resolution is reused without any network call when it is
younger than `refresh_seconds`.

**Last-known-good.** If a re-resolution fails (network error, endpoint down), the
previous mapping is kept and used. An alias that hasn't resolved is reported as an error.

**Drift.** When a re-resolution picks a different model for an alias, the change is logged and recorded in the cache history. The same alias can drift at most once per resolution.

To force a re-resolution, delete the cache file, or lower `refresh_seconds` and wait for
it to expire. The `/model` picker also forces a live refresh.

## Failure policy

- **Tolerant (default).** An alias that cannot be resolved on it, is logged as an error to .hermes/log/agent.log. The other targets still register, and a
  previously resolved alias keeps its last-known-good value.
- **Strict (`strict: true`).** Any failures raises an error during plugin load. Nothing is registered, and Hermes reports the failed import.
- **Config errors** (unknown key, wrong type, empty pattern list) are always logged in the UI and agent.log. The message names the exact key path. For example, `model-aliases: invalid config: provider_alias_to_many_model_aliases.ocg-alias.glm-latest.filter.minContext: expected a positive integer`.

## Contributing

Bugs and pull requests are welcome. By contributing you agree that your contributions
are licensed under the MIT License (see [License](#license)).

### Reporting a bug

Open a [GitHub issue](https://github.com/lytcode-llc/model-aliases/issues) and include:

- your OS, Python version and `hermes --version` output
- the relevant part of your `model_aliases:` section (redact keys and URLs)
- the plugin log lines (`hermes logs`, logger `model-aliases`) and the full traceback
- steps to reproduce
- the resolved map from the cache file, if it exists

A failing `match` glob against a known catalog is the most useful thing to include.

Check the open and closed issues before opening a new one, so a fix already in flight is
not duplicated. For a security vulnerability, report it privately to
security@nousresearch.com instead of a public issue.

### Submitting a pull request

- **Branch from `main`** and name it `fix/…`, `feat/…`, `docs/…`, `test/…` or
  `refactor/…` followed by a short description.
- **Keep the change focused**: one logical change per pull request.
- **Run the tests** before opening it:

  ```bash
  python -m pytest tests/ -q
  MODEL_ALIASES_SMOKE_HOME=$(mktemp -d) python tests/integration_smoke.py
  hermes plugins validate .
  ```

  The smoke test imports the installed Hermes, so run it with the interpreter Hermes
  itself uses (`~/.hermes/hermes-agent/venv/bin/python`, or any Python where `hermes_cli`
  and `providers` are importable).

- **Test manually**: start Hermes and exercise the path you changed. A code change
  only takes effect after `hermes gateway restart`, since plugins are discovered once
  per process.
- **Check cross-platform impact**: consider macOS, Linux, WSL2 and native Windows.
  Never assume Unix paths.
- **New behavior needs a unit test**; changes to the Hermes seam need the smoke test
  updated too. A new configuration key needs a row in the configuration reference.
- **In the description**, say what changed and why, how to test it, which platforms you
  tested on, and reference any related issue.

### Commit messages

Conventional Commits:

```
<type>(<scope>): <description>
```

| Type | Use for |
| --- | --- |
| `fix` | Bug fixes |
| `feat` | New features |
| `docs` | Documentation |
| `test` | Tests |
| `refactor` | Code restructuring |
| `chore` | Build, CI, dependency updates |

### Code standards

- **PEP 8**, with practical exceptions. Comments only where they explain non-obvious
  intent, trade-offs or API quirks.
- **Catch specific exceptions.** Use `logger.warning()` / `logger.error()` with
  `exc_info=True` for unexpected errors, and name the offending key path in the
  message so it is actionable.
- **Profile-safe paths**: never hardcode `~/.hermes`. Use `get_hermes_home()` from
  `hermes_constants` for code paths and `display_hermes_home()` for user-facing
  messages.
- `config.py`, `resolver.py` and `state.py` stay pure: no network, no filesystem, no
  Hermes imports. `catalog.py` owns all network access (models.dev and live
  `/models`) behind the `_fetch_json` seam so tests can stub it. The Hermes seams stay
  in `plugin.py` and `profile.py`. Keep `normalize_model_id()` free of I/O, it is on
  the hot path.
- The naming guard mirrors Hermes' early-return families as frozen literals
  (`_AGGREGATORS`, `_DOT_TO_HYPHEN` in `model_aliases/plugin.py`) and stays on public
  APIs only. `tests/test_naming_guard_drift.py` fails if Hermes changes those
  families — update the literals and bump the pin in the same pull request. Do not
  import Hermes' private lists at runtime; that is what the catalog admission check
  flags.
- Use type hints and a module docstring that states the contract, and follow the
  existing frozen-dataclass and pure-function style.

## License

[MIT](LICENSE) - Copyright (c) 2026 Paul Chason.
