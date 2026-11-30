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
- [Limitations](#limitations)
- [Development](#development)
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
| *group key* | string | yes | The provider alias you choose. Must not fall into an early-return family or be rewritten by provider-alias canonicalization, see [the naming guard](#the-naming-guard). |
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

Where an alias id can be used, verified against the Hermes call sites:

| Config surface | Resolves | Notes |
| --- | --- | --- |
| `model.default` | yes | Normalized at agent init. On the early-return families it needs the group name. |
| `auxiliary.<task>.model`, including `vision` | yes | The auxiliary builder normalizes the model for the task's provider. |
| `fallback_providers[].model` | yes | Normalized per fallback entry. |
| `/model` picker | yes | The picker lists real ids plus alias ids. |
| `delegation.model` | yes | Delegated children normalize the same way. |
| `custom_providers[].model` | yes | Custom entries are wrapped like bundled providers, so their default model id is normalized too, and an alias slug is resolved through the wrap. |
| `x_search.model` | no | The x_search tool calls xAI directly with the literal id, outside the provider profile seam. Use a concrete xAI model id there. |

### Provider families that never reach a profile

The plugin always answers on the provider profile: on every provider it wraps,
`normalize_model_id()` returns the resolved id and `fetch_models()` lists the real ids
plus the alias ids.

Hermes' generic normalization, `normalize_model_for_provider()`, asks that profile for
most providers, but a few families return before they do:

| Family | What `normalize_model_for_provider()` returns |
| --- | --- |
| `openrouter`, `nous`, `ai-gateway`, `kilocode` | The vendor-prefixed id (`z-ai/glm-latest`). |
| `opencode-go`, `opencode-zen` | The name unchanged. (A custom provider whose name starts with a family slug, e.g. `opencode-go-bridge`, early-returns the same way.) |
| `anthropic` | The name with dots replaced by hyphens. |

On those providers the alias id is still translated when you pick it in `/model`,
because the picker calls the profile directly. The paths that go through the generic
normalization (`model.default`, the auxiliary tasks, the fallbacks, delegation) need
the **group name** instead of the real provider name, because the real name
early-returns before the profile is consulted:

```yaml
model:
  provider: ocg-alias          # NOT opencode-go: early-return family
  default: glm-latest          # resolves on the request path

auxiliary.anything:
  provider: ocg-alias
  model: glm-latest
```

On families that do ask the profile (gemini, groq, bedrock, custom endpoints, and so
on) the real provider name works directly, and so does the group name.

#### The naming guard

The **naming guard** makes the group name safe by construction: at load, the plugin
rejects any group name that Hermes would route away from a provider profile, so a
group name that exists always reaches the profile. A rejected name fails the load in
both tolerant and strict mode, and the message names the reason.

Two mechanisms are guarded:

- **Early-return families** — the three families in the table above. The `opencode-`
  prefix is matched conservatively, so any name starting with `opencode-` is rejected
  (for example `opencode-go-bridge`).
- **Provider-alias canonicalization** — names Hermes rewrites before any profile
  lookup, so a profile registered under that name would never be reached. Examples:
  `local` → `custom`, `fw` → `fireworks`, `claude` → `anthropic`, `kilo` → `kilocode`.

A name is also rejected when it is not already lowercase and trimmed, because Hermes
normalizes it that way before the lookup.

Rename the group to a name that is not affected; the error message names the family,
so the fix is unambiguous.

### Live example

A real configuration uses the group `ocg-alias` over the `opencode-go` provider, with
seven aliases in the group:

```yaml
model_aliases:
  provider_alias_to_many_model_aliases:
    ocg-alias:
      provider: opencode-go
      glm-latest:
        match: ["opencode-go/glm-*"]
      glm-flash-latest:
        match: ["opencode-go/glm-*-flash"]
      kimi-code-latest:
        match: ["opencode-go/kimi-*-code"]
      mimo-pro-latest:
        match: ["opencode-go/mimo-*-pro"]
      mimo-flash-latest:
        match: ["opencode-go/mimo-*-flash"]
      minimax-latest:
        match: ["opencode-go/minimax-*"]
      minimax-flash-latest:
        match: ["opencode-go/minimax-*-flash"]
```

They resolve like this, and all seven resolve through the request-path seam
(`normalize_model_for_provider('glm-latest', 'ocg-alias')` returns `glm-5.3-flash`):

```
model-aliases: opencode-go resolved {'glm-latest': 'glm-5.3-flash', 'glm-flash-latest': 'glm-5.3-flash', 'kimi-code-latest': 'kimi-k2.7-code', 'mimo-pro-latest': 'mimo-v2.6-pro', 'mimo-flash-latest': 'mimo-v2.6-flash', 'minimax-latest': 'minimax-m3.1-flash-free', 'minimax-flash-latest': 'minimax-m3.1-flash'}
```

The `/model` picker for that provider shows the 50 real ids it serves plus the 7 alias
ids on top.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `model-aliases: provider alias 'opencode-go-fast': this name falls into the OpenCode family, whose normalization never consults provider profiles. Rename it (e.g. a name that does not start with a family slug).` | The group name falls into one of the guarded mechanisms: an early-return family, or provider-alias canonicalization. | Rename the group. The message names the family, so the fix is unambiguous. See [the naming guard](#the-naming-guard). |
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
| The provider receives the alias id itself (`glm-latest`) instead of the resolved model | The provider family returns before Hermes asks the provider profile (aggregators, `opencode-*`, `anthropic`). | Use the group name in that block (`provider: ocg-alias`), or pick the alias in `/model`. See [Provider families that never reach a profile](#provider-families-that-never-reach-a-profile). |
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
younger than `refresh_seconds` and it resolves every configured alias. Otherwise the
plugin re-resolves.

**Last-known-good.** If a re-resolution fails (network error, endpoint down), the
previous mapping is kept and used. An alias that has never resolved is reported as an
error instead.

**Drift.** When a re-resolution picks a different model for an alias, the change is
logged and recorded in the cache history. The same alias can drift at most once per
resolution.

To force a re-resolution, delete the cache file, or lower `refresh_seconds` and wait for
it to expire. The `/model` picker also forces a live refresh, and a failed refresh never
wipes a good snapshot.

To see the drift lines, read the Hermes logs (`hermes logs`, i.e.
`~/.hermes/logs/agent.log`) and look for the `model-aliases` logger.

## Failure policy

- **Tolerant (default).** A target that cannot be served, or an alias that cannot be resolved on it, is logged as an error to .hermes/log/agent.log. The other targets still register, and a
  previously resolved alias keeps its last-known-good value.
- **Strict (`strict: true`).** Any of those failures raises an error during plugin load. Nothing is registered, and Hermes reports the failed import.
- **Config errors** (unknown key, wrong type, empty pattern list) are always logged in the UI and agent.log. The message names the exact key path. For example, `model-aliases: invalid config: provider_alias_to_many_model_aliases.ocg-alias.glm-latest.filter.minContext: expected a positive integer`.
- **The naming guard** is not affected by `strict`. A group name that Hermes would never
  route to a provider profile fails the load in both modes, because the name cannot work
  at runtime and silently so.

## Limitations

- There is deliberately no `pin` option. A pinned alias is just a model id, and
  `model.default` already covers that without this plugin. A pin would also freeze the
  one thing this plugin exists to keep fluid.
- On the provider families listed in
  [Provider families that never reach a profile](#provider-families-that-never-reach-a-profile),
  `model.default`, the auxiliary tasks, the fallbacks and delegation need the group
  name (the real name keeps the literal alias id; `/model` resolves it).
- The group name forfeits the family's real-id repairs: under a group over the
  `anthropic` provider a dotted id (`claude-3.5-sonnet`) is no longer hyphenated, and
  under a group over the `opencode-go` provider a vendor-prefixed id
  (`z-ai/glm-5.3-flash`) is no longer stripped. Use the real provider name for those
  concrete ids.
- `x_search.model` is not normalized, see [Support matrix](#support-matrix).
- An **auxiliary task explicitly set to an alias** would send the alias on the wire (aux builds requests outside the chat_completions transport). Use a concrete id or `auto` (which picks the profile's concrete `default_aux_model`) for aux tasks — the recommended setup anyway.
- Targets whose api_mode is **not** `chat_completions` (e.g. `anthropic_messages`) have no transport hook: they keep wire-first normalization, so their setup adopt shows the resolved id (identity not preserved there).
- The `tts:` and `stt:` blocks carry their own provider and model ids. They do not go
  through the provider-profile seam, so alias slugs are not resolved there. Use a
  concrete model id.
- A provider block that fetches its key with `key_cmd` gives this plugin no env var to
  use. Declare `key_env` on the block instead.
- Alias display names are not customizable. The picker shows the alias id.
- Live-only model ids carry no release date, so they sort behind dated catalog models.
- A group alias and a global alias with the same slug are two different rules: the
  group rule applies to the group's target and overrides the global rule there, the
  global rule applies to every other wrapped provider.
- The config is read at plugin import. Restart Hermes after changing it.

## Development

The naming guard runs on public Hermes APIs only (catalog rule 9). Its frozen
mirror of Hermes' early-return families (`_AGGREGATORS`, `_DOT_TO_HYPHEN` in
`model_aliases/plugin.py`) is kept in sync by `tests/test_naming_guard_drift.py`,
which imports Hermes' private lists — the catalog scanner exempts tests, so
runtime code stays warning-free while drift still fails the suite.


```bash
python3 -m pytest tests/ -q                                   # 144 unit tests, no Hermes needed
MODEL_ALIASES_SMOKE_HOME=$(mktemp -d) ~/.hermes/hermes-agent/venv/bin/python tests/integration_smoke.py
```

The smoke test loads the plugin exactly the way Hermes does (real loader, real provider
registry, isolated `HERMES_HOME`, no network) and asserts that the group profile
registers under the developer's chosen name, that an alias resolves through it, that
concrete ids pass through untouched, that the picker catalog holds real ids plus alias
ids, that the request-path seam `normalize_model_for_provider()` resolves through the
group name, that the three early-return families behave as documented, that the naming
guard rejects an early-return group name, and that strict mode fails the load loudly.

Layout:

- `model_aliases/config.py` parses the `model_aliases:` section into typed dataclasses and
  rejects unknown keys. Pure.
- `model_aliases/resolver.py` matches, filters and selects. Pure.
- `model_aliases/catalog.py` sources candidates from models.dev and live `/models`. Owns
  all network access, behind the `_fetch_json` seam so tests can stub it.
- `model_aliases/state.py` owns the on-disk cache and drift history. Pure.
- `model_aliases/plugin.py` is the Hermes seam: config loading, target discovery, the
  slug-prefix ladder, the naming guard, resolution, wrapping, registration.
- `model_aliases/profile.py` wraps a provider profile and builds the `ProviderProfile` of
  a custom entry.

## Contributing

Bugs and pull requests are welcome.

- **Reporting a bug.** Include your Hermes version, the relevant part of your
  `model_aliases:` section (redact keys and URLs), the plugin log lines (`hermes logs`,
  logger `model-aliases`), and the resolved map from the cache file if it exists. A
  failing `match` glob against a known catalog is the most useful thing to include.
- **Submitting a pull request.** Branch from `main`, keep the change focused, and make
  sure both test commands pass before opening it. New behavior needs a unit test; changes
  to the Hermes seam need the smoke test updated too.
- **Code standards.** `config.py`, `resolver.py` and `state.py` stay pure: no network, no
  filesystem, no Hermes imports. `catalog.py` owns all network access (models.dev and live
  `/models`) behind the `_fetch_json` seam so tests can stub it. The Hermes seams stay in
  `plugin.py` and `profile.py`. Keep `normalize_model_id()` free of I/O, it is on the hot
  path. Import Hermes' family lists and alias tables, never duplicate them: the naming
  guard must stay true when Hermes changes. Use type hints and a module docstring that
  states the contract, keep error messages actionable (they name the offending key path),
  and follow the existing frozen-dataclass and pure-function style.

## License

[MIT](LICENSE) - Copyright (c) 2026 Paul Chason.
