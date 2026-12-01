# Troubleshooting

Symptom → cause → fix. Every message the plugin logs is quoted verbatim, so you can
match yours against this table.

| Symptom | Cause | Fix |
| --- | --- | --- |
| `model-release-aliases: provider alias 'opencode-go-fast': this name falls into the OpenCode family, whose normalization never consults provider profiles. Rename it (e.g. a name that does not start with a family slug).` | The group name falls into one of the guarded mechanisms: an early-return family, or provider-alias canonicalization. | Rename the group. The message names the family, so the fix is unambiguous. See [provider alias names to avoid](README.md#provider-alias-names-to-avoid). |
| `model-release-aliases: provider alias 'ocg-alias': slug prefix 'opencode-go' matches no bundled provider and no custom_providers entry` | The group's `provider` prefix matches nothing. | Fix the prefix, or join the group to a `custom_providers` entry by name. See [the slug-prefix ladder](README.md#the-slug-prefix-ladder). |
| `model-release-aliases: provider 'opencode-go': alias(es) 'glm-latest' matched no models (check match globs against the catalog)` | No candidate matched `match`, or every candidate was excluded or filtered out. | Turn on `debug: true` and check the resolved map. Widen `match`, drop an over-strict `exclude`, or relax `filter` (unknown context or tool support fails a requirement). |
| `model-release-aliases: alias 'glm-latest' matched no models on 'opencode-go'` | The alias is known but resolved to nothing on this provider. Logged once per (provider, alias) pair, the first time the alias is looked up there. | Same as above: the glob matches nothing this provider serves. |
| `model-release-aliases: invalid config: provider_alias_to_many_model_aliases.<group>: group must declare at least one model alias` | The group's aliases are all missing or commented out — an empty group is a config error. The whole `model_release_aliases` section is rejected, so **no** aliases register (the banner still shows your default; the first prompt falls back). | Add at least one alias to the group (or delete the group), then restart the gateway. Config errors now fail the plugin load, so Hermes shows a startup warning and lists the failure under `hermes plugins`. |
| HTTP 404 `Model not found` on a resolved id (the TUI error names your alias, not the wire id) | Some endpoints list non-model ids in `/models` — e.g. Fireworks `accounts/fireworks/routers/…` — which look like candidates but 404 on chat completions. Resolution picked one. | Add an `exclude` to the alias (e.g. `"*/routers/*"`), set `catalog_provider` on the custom entry so models.dev dates apply, clear the stale cache (`~/.hermes/cache/model-release-aliases/<target>.json`), restart. Check `agent.log` for the actual `model=` on the failing call — the TUI message labels failures with the session model. |
| `hermes_cli.runtime_provider: Primary provider auth failed (Unknown provider '<group>'). Falling back to ...` | The **running gateway process** predates the plugin/config change: Hermes discovers model-provider plugins once per process and never re-imports them, so a long-lived gateway holds the old registration. A new chat session reuses that same process — launching one does not reload plugins. | Restart the gateway process, then start a new session. (After plugin or `model_release_aliases:` edits, always restart the gateway — not just the chat.) |
| `model-release-aliases: custom provider 'fw-alias': model 'kimi-code-latest' is a known alias but matched no models on this provider (check match globs against the catalog)` | A custom entry's `model` or `default_model` holds a known alias that resolves to nothing there. | Widen the alias's `match`, or point the entry at a concrete id. |
| The alias resolves but the agent reports an unknown model | The resolved id is not served by the provider, for example a catalog entry the endpoint does not implement. | Narrow `match` to the ids the endpoint really serves, or point `catalog_provider` at the right models.dev entry. |
| The alias points at an old model after the provider released a new one | The cached resolution is younger than `refresh_seconds`. | Lower `refresh_seconds`, delete `~/.hermes/cache/model-release-aliases/opencode-go.json`, or open the `/model` picker, which forces a live refresh. |
| Plugin does not load and Hermes reports an import error | `strict: true` and something failed: an unknown provider, an unresolvable alias, or a custom entry whose model alias resolved to nothing. | Read the message, it names the provider and the alias. Fix the cause, or set `strict: false` to degrade instead. |
| `model-release-aliases: invalid config: <path>: <message>` | A typo or a wrong type in the `model_release_aliases:` section. | Fix the key path named in the message. Nothing is registered until it is valid. |
| `unknown provider 'x' (not bundled, not under custom_providers/providers:)` | The provider name is neither a bundled provider nor a block under `custom_providers:` or `providers:`. | Add the block with an endpoint and reference it by that name, or point a group at it. |
| The provider receives the alias id itself (`glm-latest`) instead of the resolved model | The provider family returns before Hermes asks the provider profile (aggregators, `opencode-*`, `anthropic`). | Use the group name in that block (`provider: ocg-alias`), or pick the alias in `/model`. See [Several providers don't normalize model ID's](README.md#several-providers-dont-normalize-model-ids). |
| The new alias is ignored | The config is read at plugin import only. | Restart Hermes after editing `model_release_aliases:`. |
| `hermes doctor` does not show the provider as configured | The provider exposes no key env var (`key_env` unset, or the bundled provider has no non-URL env var). | Set `key_env` on the provider block. The wrapper carries the provider's own credential env var into the wrapped profile, so nothing else changes. |

## Where the messages live

| Destination | What lands there |
| --- | --- |
| `~/.hermes/logs/agent.log` | Every plugin log line, including tolerant-mode errors. `hermes logs` shows them; the logger name is `model-release-aliases`. |
| The Hermes Agent UI | Plugin **load** failures only — config errors, strict-mode failures, and naming-guard rejections. These raise during import, so Hermes reports them at startup and lists them under `hermes plugins`. Tolerant-mode resolution errors are *not* surfaced in the UI; grep the log for them. |
| The failed request | The provider's own error (404, unknown model), with the **alias** named, not the resolved id. The wire id is in `agent.log` as `model=`. |

## Reading the resolved map

Turn on `debug: true` in the `model_release_aliases:` section to log what each alias resolved
to, then check the cache file for the target:

```
~/.hermes/cache/model-release-aliases/<target>.json
```

Its `resolved` map is the alias → model id mapping. A stale entry explains an alias
that still points at an old model: delete the file, or lower `refresh_seconds` and
wait for it to expire. See [Cache and drift](README.md#cache-and-drift).
