"""Candidate sourcing: models.dev catalog + a provider's live /models endpoint.

HTTP goes through the ``_fetch_json`` seam so tests can monkeypatch it.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .resolver import Candidate, make_candidate

DEFAULT_MODELS_DEV_URL = "https://models.dev/api.json"
MAX_RESPONSE_BYTES = 20 * 1024 * 1024  # a misbehaving endpoint must not OOM the agent
logger = logging.getLogger("model-release-aliases")


@dataclass(frozen=True)
class ProviderDescriptor:
    """Where and how to fetch candidates for one target provider."""

    name: str  # target provider string as configured
    base_url: str = ""  # "" = unknown/no endpoint
    models_url: str = ""  # explicit models endpoint; else base_url + "/models"
    models_dev_id: str = ""  # models.dev provider key ("" = none possible)
    api_key_env: str = ""  # env var holding Bearer token for live fetch


DEFAULT_USER_AGENT = (
    "model-release-aliases/0.1.0 (hermes-model-provider-plugin; "
    "+https://github.com/lytcode-llc/model-release-aliases)"
)


class _SameOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse redirects that change scheme or host on credential-carrying requests.

    urllib's default handler forwards every request header — including
    Authorization — to the redirect target, so a 30x from the endpoint to
    another origin would leak the Bearer token. Same-origin redirects follow
    normally. Used only when the request carries an Authorization header.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = urllib.parse.urlparse(req.full_url)
        new = urllib.parse.urlparse(newurl)
        if old.scheme != new.scheme or (old.netloc or "").lower() != (new.netloc or "").lower():
            raise urllib.error.HTTPError(
                req.full_url,
                code,
                f"refusing cross-origin redirect to {newurl} from an "
                "Authorization-carrying request",
                headers,
                fp,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# Opener for Authorization-carrying fetches (see the handler docstring).
_AUTH_OPENER = urllib.request.build_opener(_SameOriginRedirectHandler())


def _fetch_json(url: str, *, headers: dict[str, str] | None = None, timeout: float = 3.0) -> object:
    """GET ``url`` and parse the body as JSON. Raises on HTTP/network/JSON errors.

    Sends a descriptive User-Agent unless the caller provides one: models.dev
    and several provider endpoints 403 the stock Python-urllib agent, which
    silently emptied the candidate catalog. Credential-carrying requests use a
    redirect handler that refuses to forward the Authorization header
    cross-origin."""
    merged: dict[str, str] = dict(headers or {})
    if not any(k.lower() == "user-agent" for k in merged):
        merged["User-Agent"] = DEFAULT_USER_AGENT
    req = urllib.request.Request(url, headers=merged)
    open_fn = (
        _AUTH_OPENER.open
        if any(k.lower() == "authorization" for k in merged)
        else urllib.request.urlopen
    )
    with open_fn(req, timeout=timeout) as resp:
        body = resp.read(MAX_RESPONSE_BYTES + 1)
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError(f"response from {url} exceeds {MAX_RESPONSE_BYTES} bytes")
    return json.loads(body)


def fetch_models_dev(*, timeout: float = 3.0) -> dict | None:
    """Fetch the models.dev catalog. None on any failure; never raises."""
    try:
        payload = _fetch_json(DEFAULT_MODELS_DEV_URL, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - network layer may raise anything
        logger.debug("model-release-aliases: models.dev fetch failed: %s", exc)
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _lookup_provider(catalog: dict, desc: ProviderDescriptor) -> dict | None:
    """Look up the provider entry: models_dev_id first, then name."""
    if not isinstance(catalog, dict):
        return None
    keys = [k for k in (desc.models_dev_id, desc.name) if k]
    for key in keys:
        entry = catalog.get(key)
        if isinstance(entry, dict):
            return entry
    return None


def models_dev_candidates(catalog: dict, desc: ProviderDescriptor) -> list[Candidate]:
    """Candidates from a models.dev-shaped catalog for ``desc``. Unknown -> []."""
    entry = _lookup_provider(catalog, desc)
    if entry is None:
        return []
    models = entry.get("models")
    if not isinstance(models, dict):
        return []
    out: list[Candidate] = []
    for model_id, model_entry in models.items():
        if not isinstance(model_entry, dict):
            continue
        try:
            out.append(make_candidate(model_entry, model_id=model_id))
        except Exception as exc:  # noqa: BLE001 - one bad entry must not kill the list
            logger.debug("model-release-aliases: skipping bad models.dev entry %s: %s", model_id, exc)
    return out


def _first_str(item: dict, keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = item.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _item_context(item: dict) -> int | None:
    for key in ("context_length", "context_window", "max_input_tokens"):
        value = item.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def parse_models_endpoint(payload: object) -> list[tuple[str, int | None]]:
    """Normalize a live /models payload into ``[(id, context), ...]``.

    Accepts a JSON list, ``{"data": [...]}`` or ``{"models": [...]}``; items
    are strings or dicts with ``id``/``name``/``model``. Malformed -> [].
    """
    if isinstance(payload, dict):
        items = payload.get("data")
        if not isinstance(items, list):
            items = payload.get("models")
        if not isinstance(items, list):
            return []
        default_ctx = payload.get("context_length")
        if not isinstance(default_ctx, int) or isinstance(default_ctx, bool):
            default_ctx = None
    elif isinstance(payload, list):
        items = payload
        default_ctx = None
    else:
        return []

    seen: set[str] = set()
    rows: list[tuple[str, int | None]] = []
    for item in items:
        if isinstance(item, str) and item:
            model_id = item
            ctx = default_ctx
        elif isinstance(item, dict):
            model_id = _first_str(item, ("id", "name", "model"))
            if model_id is None:
                continue
            ctx = _item_context(item)
            if ctx is None:
                ctx = default_ctx
        else:
            continue
        if model_id in seen:
            continue
        seen.add(model_id)
        rows.append((model_id, ctx))
    return rows


def fetch_live_ids(desc: ProviderDescriptor, *, timeout: float = 3.0) -> list[tuple[str, int | None]] | None:
    """Fetch and parse the provider's live /models endpoint. None on any failure."""
    if desc.models_url:
        url = desc.models_url
    elif desc.base_url:
        url = desc.base_url.rstrip("/") + "/models"
    else:
        return None
    try:
        headers: dict[str, str] = {}
        if desc.api_key_env:
            # Profile-scoped credential read (published plugin API): in a
            # gateway serving several profiles, os.environ holds the launch
            # profile's key, not the active one's.
            from agent.secret_scope import get_secret

            token = get_secret(desc.api_key_env)
            if token:
                headers["Authorization"] = f"Bearer {token}"
        payload = _fetch_json(url, headers=headers, timeout=timeout)
        return parse_models_endpoint(payload)
    except Exception as exc:  # noqa: BLE001 - network layer may raise anything
        logger.debug("model-release-aliases: live models fetch failed for %s: %s", desc.name, exc)
        return None


def live_candidates(rows: list[tuple[str, int | None]]) -> list[Candidate]:
    """Thin Candidates from live rows; all other metadata stays unknown."""
    return [Candidate(id=model_id, context=ctx) for model_id, ctx in rows]


def merge_candidates(
    models_dev_list: list[Candidate],
    live_list: list[tuple[str, int | None]],
) -> list[Candidate]:
    """Union by id; models.dev entries win (full metadata), order preserved."""
    merged: list[Candidate] = []
    seen: set[str] = set()
    for cand in models_dev_list:
        if cand.id in seen:
            continue
        seen.add(cand.id)
        merged.append(cand)
    for row in live_list:
        model_id = row[0]
        if model_id in seen:
            continue
        seen.add(model_id)
        merged.extend(live_candidates([row]))
    return merged
