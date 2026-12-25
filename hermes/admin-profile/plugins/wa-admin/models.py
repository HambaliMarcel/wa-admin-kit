"""Every model call the plugin makes, and what it costs."""
import os

from .base import CFG, _db, _env, _lock, _whatsapp_dm, log

ADMIN_MODEL = (CFG.get("models") or {}).get("admin", "claude-sonnet-5-5")
ADMIN_EFFORT = (CFG.get("models") or {}).get("admin_effort", "low")   # medium ~20% pricier, same feel in the sim
MODEL = (CFG.get("models") or {}).get("helper", "claude-haiku-5-5")


# USD per million tokens: input, output, cache read, cache write. A key matches any model name that contains it;
# `prices:` in business.yaml overrides or adds rows.
PRICES = {"sonnet": (2.0, 10.0, 0.10, 2.50), "haiku": (0.10, 0.50, 0.01, 0.125), **(CFG.get("prices") or {})}
_api = None


def usd(model, inp, out, cache_read=0, cache_write=0):
    key = max((k for k in PRICES if k in model), key=len, default=None)
    if key is None:
        log.warning("wa-admin: no price for model %s, counted at the highest one", model)
        price = max(PRICES.values(), key=lambda p: p[1])
    else:
        price = PRICES[key]
    return sum(n * p for n, p in zip((inp, out, cache_read, cache_write), price)) / 1e6


def _add_cost(jid, model, inp, out, cache_read=0, cache_write=0):
    try:
        cost = usd(model, inp or 0, out or 0, cache_read or 0, cache_write or 0)
        with _lock, _db() as c:
            c.execute("UPDATE leads SET cost_usd=COALESCE(cost_usd,0)+? WHERE jid=?", (cost, jid))
    except Exception as e:                       # bookkeeping must never cost the prospect a reply
        log.warning("wa-admin: cost of a %s call not recorded: %r", model, e)


def _ask(jid, timeout, retries, **req):
    """Every model call this plugin makes goes through here, so its cost lands on the lead."""
    global _api
    if _api is None:
        import anthropic
        _api = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    resp = _api.with_options(timeout=timeout, max_retries=retries).messages.create(**req)
    u = resp.usage
    _add_cost(jid, req["model"], u.input_tokens, u.output_tokens, getattr(u, "cache_read_input_tokens", 0),
              getattr(u, "cache_creation_input_tokens", 0))
    return resp


def _no_thinking(model):
    """Only Haiku takes a "disabled" thinking block; Sonnet rejects it."""
    return {"thinking": {"type": "disabled"}} if "haiku" in model else {}


def on_post_api_request(model="", usage=None, **kwargs):
    """The reply itself is the gateway's call, not ours: add its cost here."""
    jid = _env("HERMES_SESSION_CHAT_ID")
    if usage and jid and _whatsapp_dm():
        _add_cost(jid, str(model or ADMIN_MODEL), usage.get("input_tokens"), usage.get("output_tokens"),
                  usage.get("cache_read_tokens"), usage.get("cache_write_tokens"))
