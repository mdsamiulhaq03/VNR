"""The language model behind AI casting: an online service (Gemini by default) or a local
Ollama, behind one call that returns a JSON object.

The model is used for one thing only: choosing voices for characters, creating a voice
when none fits, and filling the casting fields of a character's profile (app/ai_cast.py).
Nothing is sent anywhere unless AI casting is switched on in Settings.

Never log the API key or any dialogue: only provider, model, sizes, times and errors.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from . import applog

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
GEMINI_MODEL = "gemini-3.5-flash"
OLLAMA_URL = "http://127.0.0.1:11434"
OLLAMA_MODEL = "qwen3:4b"
OLLAMA_KEEP_ALIVE = "30s"      # the model leaves the GPU soon after, so the voices get it back

ONLINE_TIMEOUT = 60.0
OLLAMA_TIMEOUT = 180.0         # a 4B model on the CPU is slow

# Errors worth trying the local model for, when the online one fails.
FALLBACK_KINDS = {"auth", "rate_limit", "blocked", "network", "timeout", "bad_json", "no_key",
                  "no_model",
                  "server"}


class LlmError(Exception):
    """kind: auth, no_key, rate_limit, blocked, network, timeout, not_running (Ollama),
    no_model (Ollama), bad_json, server."""

    def __init__(self, kind: str, message: str = "", retry_after: float = 0.0):
        super().__init__(message or kind)
        self.kind = kind
        self.retry_after = retry_after


@dataclass
class Provider:
    kind: str                  # "online" | "ollama"
    url: str
    model: str
    key: str = ""

    @property
    def label(self) -> str:
        return f"{'Ollama' if self.kind == 'ollama' else 'online'} · {self.model}"


# ---------------------------------------------------------------- the key (.env)
def _env_files() -> list[Path]:
    """Where a .env with GEMINI_API_KEY may be: next to the exe / main.py, and the
    working folder."""
    import sys
    out = []
    if getattr(sys, "frozen", False):
        out.append(Path(sys.executable).resolve().parent / ".env")
    out.append(Path(__file__).resolve().parent.parent / ".env")
    out.append(Path.cwd() / ".env")
    try:
        from .config import config_dir
        out.append(config_dir() / ".env")          # %APPDATA%\VNReader\.env
    except OSError:
        pass
    seen, uniq = set(), []
    for p in out:
        if str(p).lower() not in seen:
            seen.add(str(p).lower())
            uniq.append(p)
    return uniq


def read_env_file(path: Path) -> dict[str, str]:
    """KEY=value lines ('#' comments, optional quotes). Missing file: {}."""
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return out
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip().removeprefix("export ").strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        out[k] = v
    return out


def env_key(name: str = "GEMINI_API_KEY") -> str:
    """The key from the environment, else from a .env file ('' when there's none)."""
    v = (os.environ.get(name) or "").strip()
    if v:
        return v
    for p in _env_files():
        v = (read_env_file(p).get(name) or "").strip()
        if v:
            return v
    return ""


def providers(settings) -> tuple[Provider, Provider]:
    """(online, ollama) from the settings. The online key: Settings first, else
    GEMINI_API_KEY (environment or .env)."""
    online = Provider("online", (settings.ai_online_url or GEMINI_URL).rstrip("/"),
                      settings.ai_online_model or GEMINI_MODEL,
                      (settings.ai_online_key or "").strip() or env_key())
    ollama = Provider("ollama", (settings.ai_ollama_url or OLLAMA_URL).rstrip("/"),
                      settings.ai_ollama_model or OLLAMA_MODEL)
    return online, ollama


def chain(settings) -> list[Provider]:
    """The providers to try, in order: the chosen one, then Ollama when the online one
    fails (if that's switched on)."""
    online, ollama = providers(settings)
    if settings.ai_provider == "ollama":
        return [ollama]
    return [online, ollama] if settings.ai_fallback_ollama else [online]


# ---------------------------------------------------------------- parsing
_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.I)
_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)


def parse_json(text: str) -> dict:
    """The JSON object in a reply (code fences, <think> blocks and chatter around it
    are dropped)."""
    if not text or not text.strip():
        raise LlmError("blocked", "the reply was empty")
    t = _THINK.sub("", text).strip()
    t = _FENCE.sub("", t).strip()
    try:
        v = json.loads(t)
    except ValueError:
        a, b = t.find("{"), t.rfind("}")
        if a < 0 or b <= a:
            raise LlmError("bad_json", "the reply wasn't JSON") from None
        try:
            v = json.loads(t[a:b + 1])
        except ValueError:
            raise LlmError("bad_json", "the reply wasn't valid JSON") from None
    if not isinstance(v, dict):
        raise LlmError("bad_json", "the reply wasn't a JSON object")
    return v


# ---------------------------------------------------------------- requests
def _post(url: str, body: dict, headers: dict, timeout: float, ollama: bool):
    import requests
    try:
        return requests.post(url, json=body, headers=headers, timeout=timeout)
    except requests.exceptions.Timeout:
        raise LlmError("timeout", "the model took too long to answer") from None
    except requests.exceptions.ConnectionError:
        if ollama:
            raise LlmError("not_running", "Ollama isn't running") from None
        raise LlmError("network", "no connection to the AI service") from None
    except requests.exceptions.RequestException as e:
        raise LlmError("network", str(e)) from None


def _check_status(r, ollama: bool, model: str) -> None:
    code = r.status_code
    if code < 400:
        return
    try:
        detail = r.json()
        detail = (detail.get("error") if isinstance(detail, dict) else detail) or ""
        if isinstance(detail, dict):
            detail = detail.get("message") or ""
    except ValueError:
        detail = ""
    detail = str(detail)[:200]
    if ollama and code == 404:
        raise LlmError("no_model", f"the model {model} isn't installed: run "
                                   f"ollama pull {model}")
    if code == 404:
        raise LlmError("no_model", f"the model {model} isn't available: choose another "
                                   f"in Settings ({detail[:120]})")
    if code in (401, 403) or (code == 400 and "api key" in detail.lower()):
        raise LlmError("auth", "the API key was refused")
    if code == 429:
        try:
            wait = float(r.headers.get("Retry-After") or 0)
        except ValueError:
            wait = 0.0
        wait = wait or _retry_delay(r)
        if wait > 600 or "per day" in _raw(r):       # Gemini's free tier: 20 a day
            raise LlmError("rate_limit", "the free tier's daily limit is used up (Gemini: "
                                         "20 requests a day); it resets within a day",
                           wait or 86400)
        raise LlmError("rate_limit", "too many requests (free-tier limit)", wait)
    if code >= 500:
        raise LlmError("server", f"the AI service had an error ({code})")
    raise LlmError("server", f"HTTP {code}: {detail}" if detail else f"HTTP {code}")


def _raw(r) -> str:
    try:
        return str(r.text or "")
    except Exception:
        return ""


def _retry_delay(r) -> float:
    """Google puts the wait in the body: {"@type": ".../RetryInfo", "retryDelay": "58s"}."""
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', _raw(r))
    return float(m.group(1)) if m else 0.0


def online_body(p: Provider, system: str, user: str) -> dict:
    return {"model": p.model, "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}]}


def ollama_body(p: Provider, system: str, user: str) -> dict:
    return {"model": p.model, "stream": False, "format": "json", "think": False,
            "keep_alive": OLLAMA_KEEP_ALIVE,
            "options": {"temperature": 0.2, "num_ctx": 8192},
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}]}


RETRIES = 1                    # a busy service (503) or a short rate limit: once more
# (every try counts against a free tier's daily requests)


def chat_json(p: Provider, system: str, user: str, timeout: float | None = None) -> dict:
    """One request to one provider; the reply's JSON object. A busy service or a short
    rate limit is tried again (up to RETRIES times). Raises LlmError."""
    for attempt in range(RETRIES + 1):
        try:
            return _chat_json(p, system, user, timeout)
        except LlmError as e:
            busy = e.kind == "server" or (e.kind == "rate_limit" and 0 < e.retry_after <= 20)
            if not busy or attempt == RETRIES:
                raise
            time.sleep(max(1.5 * (attempt + 1), min(e.retry_after, 20)))
    raise LlmError("server", "the AI service is busy")


def _chat_json(p: Provider, system: str, user: str, timeout: float | None = None) -> dict:
    if p.kind == "ollama":
        r = _post(f"{p.url}/api/chat", ollama_body(p, system, user), {},
                  timeout or OLLAMA_TIMEOUT, True)
        _check_status(r, True, p.model)
        try:
            data = r.json()
        except ValueError:
            raise LlmError("bad_json", "Ollama's reply wasn't JSON") from None
        return parse_json(((data.get("message") or {}).get("content")) or "")
    if not p.key:
        raise LlmError("no_key", "no API key: add it in Settings or the .env file")
    r = _post(f"{p.url}/chat/completions", online_body(p, system, user),
              {"Authorization": f"Bearer {p.key}"}, timeout or ONLINE_TIMEOUT, False)
    _check_status(r, False, p.model)
    try:
        data = r.json()
    except ValueError:
        raise LlmError("bad_json", "the reply wasn't JSON") from None
    if isinstance(data, list):           # some errors come back as a list
        data = data[0] if data else {}
    choices = data.get("choices") or []
    if not choices:
        raise LlmError("blocked", "the service returned no answer (safety filter?)")
    c = choices[0]
    if (c.get("finish_reason") or "").lower() in ("content_filter", "safety"):
        raise LlmError("blocked", "the safety filter blocked the reply")
    return parse_json(((c.get("message") or {}).get("content")) or "")


def ask(settings, system: str, user: str, what: str = "") -> tuple[dict, Provider]:
    """Ask the chosen provider, falling back to Ollama when the online one fails (if
    that's on). Returns (reply, the provider that answered). Raises the last LlmError."""
    last: LlmError | None = None
    for p in chain(settings):
        t0 = time.monotonic()
        try:
            out = chat_json(p, system, user)
            applog.log("app", f"AI casting: {what or 'request'} answered by {p.label} in "
                              f"{time.monotonic() - t0:.1f} s")
            return out, p
        except LlmError as e:
            last = e
            applog.log("app", f"AI casting: {p.label} failed ({e.kind}: {e})")
            if p.kind == "online" and e.kind not in FALLBACK_KINDS:
                break
    raise last or LlmError("network", "no AI provider")


# ---------------------------------------------------------------- Settings → Test
def ollama_models(url: str = OLLAMA_URL, timeout: float = 4.0) -> list[str]:
    """Installed Ollama models. Raises LlmError(not_running)."""
    import requests
    try:
        r = requests.get(f"{url.rstrip('/')}/api/tags", timeout=timeout)
        r.raise_for_status()
        return sorted(m.get("name", "") for m in (r.json().get("models") or [])
                      if m.get("name"))
    except (requests.exceptions.RequestException, ValueError):
        raise LlmError("not_running", "Ollama isn't running") from None


def _same_model(a: str, b: str) -> bool:
    norm = lambda s: s if ":" in s else s + ":latest"       # noqa: E731
    return norm(a.strip().lower()) == norm(b.strip().lower())


def test(p: Provider) -> str:
    """A one-line check: what works, or a LlmError with what to do."""
    if p.kind == "ollama":
        models = ollama_models(p.url)
        if not any(_same_model(m, p.model) for m in models):
            raise LlmError("no_model", f"{p.model} isn't installed. Run: ollama pull "
                                       f"{p.model}")
    t0 = time.monotonic()
    # (Ollama: the first call after a model is installed can take a minute: warm-up)
    out = chat_json(p, "Reply with JSON only.", 'Reply with {"ok": true}.',
                    timeout=None if p.kind == "ollama" else 60)
    if not out.get("ok"):
        raise LlmError("bad_json", "the model answered, but not as asked")
    return f"{p.label} works ({time.monotonic() - t0:.1f} s)"
