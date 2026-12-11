"""SWITCHED OFF - the old pay-per-use API brain (Claude Console credits), kept only as a backup.

KIRO now runs on the user's Claude subscription through core/brain.py. Nothing imports this
file at run time. To use the API again it would need an adapter to brain.py's run() interface.
"""
import json
import time

import anthropic

MAX_TOKENS = 16000
FALLBACK_BETA = "server-side-fallback-2026-07-01"
EFFORTS = ["low", "medium", "high", "xhigh", "max"]

# Models that support the server-side refusal fallback ("fallbacks": "default").
FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}

# Approximate list prices in USD per million tokens (input, output), for the picker only.
# Check platform.claude.com for current prices.
PRICES = {
    "claude-fable-5-2": (8, 40), "claude-fable-5-1": (10, 50), "claude-fable-5": (10, 50),
    "claude-opus-5-5": (4, 20), "claude-opus-5": (5, 25), "claude-opus-4-8": (5, 25),
    "claude-opus-4-7": (5, 25), "claude-opus-4-6": (5, 25),
    "claude-sonnet-5-5": (2, 10), "claude-sonnet-5": (2, 10), "claude-sonnet-4-6": (3, 15),
    "claude-haiku-5-5": (0.10, 0.50),
}

NOTES = {
    "claude-fable-5-2": "most capable, slowest, most expensive",
    "claude-opus-5-5": "recommended: strong and good value",
    "claude-sonnet-5-5": "fast, cheaper, good for everyday tasks",
    "claude-haiku-5-5": "fastest and cheapest, for simple tasks",
}

# Used when the model list cannot be fetched.
STATIC_MODELS = [
    {"id": m, "name": m.replace("claude-", "Claude ").replace("-", " ").title(), "efforts": EFFORTS}
    for m in ("claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5", "claude-haiku-5-5")
]


def _price_text(model_id: str) -> str:
    p = PRICES.get(model_id)
    if not p:
        return ""
    fmt = lambda x: f"${x:g}"  # noqa: E731
    return f"{fmt(p[0])} in / {fmt(p[1])} out per 1M tokens"


class ClaudeBrain:
    name = "Claude"

    def __init__(self, settings):
        self.settings = settings
        self._client = None
        self.model_efforts: dict[str, list[str]] = {}

    @property
    def client(self) -> anthropic.Anthropic:
        if self._client is None:
            self._client = anthropic.Anthropic(max_retries=3, timeout=600.0)
        return self._client

    def reset(self):
        """Forget the client so a new sign-in is picked up."""
        self._client = None

    # ---------- model list for the pickers ----------
    def list_models(self, force: bool = False) -> list[dict]:
        """Models this account can use that support adaptive thinking + effort (what KIRO needs)."""
        cached = getattr(self, "_models_cache", None)
        if cached and not force and time.time() - cached[0] < 300:
            return cached[1]
        out = self._fetch_models()
        if out is not STATIC_MODELS:
            self._models_cache = (time.time(), out)
        return out

    def _fetch_models(self) -> list[dict]:
        try:
            out = []
            for m in self.client.models.list(limit=100):
                d = m.model_dump() if hasattr(m, "model_dump") else dict(m)
                caps = d.get("capabilities") or {}
                thinking = ((caps.get("thinking") or {}).get("types") or {}).get("adaptive") or {}
                effort = caps.get("effort") or {}
                if caps and (not thinking.get("supported") or not effort.get("supported")):
                    continue  # e.g. Claude Haiku 4.5: no adaptive thinking / effort
                efforts = [e for e in EFFORTS if (effort.get(e) or {}).get("supported", not caps)]
                out.append({"id": d["id"], "name": d.get("display_name") or d["id"], "efforts": efforts or EFFORTS})
            if not out:
                return STATIC_MODELS
        except Exception:
            return STATIC_MODELS
        order = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"]
        out.sort(key=lambda m: order.index(m["id"]) if m["id"] in order else len(order))
        for m in out:
            m["price"] = _price_text(m["id"])
            m["note"] = NOTES.get(m["id"], "")
            self.model_efforts[m["id"]] = m["efforts"]
        return out

    def _effort_for(self, model: str, effort: str) -> str:
        allowed = self.model_efforts.get(model)
        if allowed and effort not in allowed:
            return "high" if "high" in allowed else allowed[-1]
        return effort

    # ---------- requests ----------
    def agent_turn(self, *, system: str, messages: list, tools: list, container: str | None = None):
        model = self.settings.get("model", "claude-opus-5-5")
        kwargs = dict(
            model=model,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=messages,
            tools=tools,
            thinking={"type": "adaptive", "display": "summarized"},
            output_config={"effort": self._effort_for(model, self.settings.get("effort", "high"))},
            cache_control={"type": "ephemeral"},
        )
        if container:
            kwargs["container"] = container
        if self.settings.get("use_refusal_fallback", True) and model in FALLBACK_MODELS:
            # If Claude's safety check declines a request, the API re-runs it on a fallback model.
            return self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
        return self.client.messages.create(**kwargs)

    def structured(self, *, system: str, prompt: str, json_schema: dict, effort: str | None = None) -> dict | None:
        model = self.settings.get("model", "claude-opus-5-5")
        resp = self.client.messages.create(
            model=model,
            max_tokens=8000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": self._effort_for(model, effort or self.settings.get("check_effort", "low")),
                           "format": {"type": "json_schema", "schema": json_schema}},
        )
        if resp.stop_reason in ("refusal", "max_tokens"):
            return None
        text = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return None

    def check_connection(self) -> tuple[bool, str]:
        """Sign-in check (free) plus one tiny request (fractions of a cent) to see if the account has credits."""
        try:
            self.reset()
            self.client.models.list(limit=1)
            self.list_models(force=True)
        except anthropic.AuthenticationError:
            return False, "Not signed in, or the sign-in expired. Click 'Sign in' and approve in the browser."
        except anthropic.APIConnectionError:
            return False, "Cannot reach api.anthropic.com (network, proxy or antivirus HTTPS scanning)."
        except Exception as e:
            msg = str(e)
            if "authentication" in msg.lower():
                return False, "Not signed in yet. Click 'Sign in' and approve in the browser."
            return False, f"{type(e).__name__}: {msg}"
        try:
            self.client.messages.create(model="claude-haiku-5-5", max_tokens=32,
                                        output_config={"effort": "low"},
                                        messages=[{"role": "user", "content": "Reply with OK"}])
        except anthropic.BadRequestError as e:
            if "credit balance" in str(e).lower():
                return False, ("Signed in correctly, but this Claude Console account has no API credits. "
                               "Add credits at platform.claude.com -> Billing, then test again.")
            return False, f"Signed in, but a test request failed: {getattr(e, 'message', e)}"
        except anthropic.APIError as e:
            return False, f"Signed in, but a test request failed: {type(e).__name__}: {getattr(e, 'message', e)}"
        return True, "Connected: signed in and the account can run requests."


def friendly_api_error(e: Exception) -> str:
    msg = getattr(e, "message", None) or str(e)
    low = msg.lower()
    if "credit balance" in low:
        return ("Your Claude Console account has no API credits, so I can't think yet. "
                "Add credits at platform.claude.com -> Billing, then send the task again. Your sign-in is fine.")
    if "authentication method" in low or isinstance(e, anthropic.AuthenticationError):
        return "I am not signed in to Claude. Open Settings, click 'Sign in', approve in the browser, then try again."
    if isinstance(e, anthropic.RateLimitError):
        return "Claude is rate-limiting this account right now. Wait a minute and try again."
    if isinstance(e, anthropic.NotFoundError):
        return "The selected model is not available to this account. Pick another model at the top of the chat."
    if isinstance(e, anthropic.APIConnectionError):
        return "I can't reach api.anthropic.com (network, proxy or antivirus HTTPS scanning)."
    return f"The AI request failed: {type(e).__name__}: {msg}"
