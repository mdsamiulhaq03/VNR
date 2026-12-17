"""Client for a locally running VoiceStudio (https://github.com/debpalash/voicestudio).

Speech:   POST /v1/audio/speech  {"input", "voice", "instruct", "seed", "language", ...}
Profiles: GET/POST /profiles, DELETE /profiles/{id}
A character's voice is either a saved profile, or a voice *design* (instruct tags + seed).
"""
from __future__ import annotations

import contextlib
import sys
import threading
import time
from typing import Callable

import requests

from .. import applog, profiling
from .base import TTSCancelled, TTSEngine, TTSError

# VoiceStudio makes one thing at a time and answers 429 ("busy") to anything sent
# meanwhile. So requests are sent one at a time; the line being read goes first and
# background work (new voices) waits its turn.
BUSY_WAIT_FG = 30.0        # how long a line keeps retrying a 429
BUSY_WAIT_BG = 120.0       # how long background work keeps retrying a 429
TEMPORARY = ("HTTP 429", "HTTP 503", "unreachable")   # errors worth retrying later
_RANK = {"line": 0, "bg": 1, "idle": 2}


def is_temporary(err: Exception | str) -> bool:
    """VoiceStudio was busy or not reachable: try again later, not a real failure."""
    return any(t in str(err) for t in TEMPORARY)


# Since VoiceStudio 0.6.1 a generate that overran its time limit no longer makes every
# later request wait it out: they fail at once, and the message asks for a backend
# restart ("... restart the backend (Settings → Logs → Restart backend) ...").
#   "cannot be interrupted": a model *load* was abandoned. It never ends by itself.
#   otherwise ("An earlier generation ran past its time limit"): the stuck render
#   frees the model when it finishes, so it is worth waiting a little first.
def restart_advice(text: str) -> str:
    """'' if this error text doesn't ask for a restart, else 'now' (it never recovers by
    itself) or 'wait' (it may recover once the stuck job ends)."""
    low = (text or "").lower()
    if "restart the backend" not in low:
        return ""
    return "now" if "cannot be interrupted" in low else "wait"


# Engine ids as VoiceStudio names them -> what the status bar shows.
ENGINE_LABEL = {"omnivoice": "OmniVoice", "omnivoice-subprocess": "OmniVoice"}


def engine_label(engine_id: str) -> str:
    return ENGINE_LABEL.get(engine_id or "", engine_id or "OmniVoice")


class VoiceStudioEngine(TTSEngine):
    name = "voicestudio"

    def __init__(self, base_url: str = "http://127.0.0.1:3900", api_key: str = "",
                 timeout: float = 180.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self._session = requests.Session()
        self._ok_until = 0.0
        self._ok = False
        self.num_step: int | None = None    # diffusion steps: 6 instant, 12 balanced, None = best
        self.model = "tts-1"                # sent as "model" ("tts-1" = the active engine)
        self._gate = threading.Condition()
        self._busy = False
        self._waiting: list[dict] = []       # requests waiting for their turn
        self._line_holds = 0                 # lines being prepared (see line_coming)
        self._local = threading.local()
        # Idle work (voices made ahead, lines further ahead) only runs while this is
        # true: set by the app ("prepare ahead" on).
        self.idle_ok: Callable[[], bool] = lambda: True
        self.info: dict = {}                 # /health: {"device", "version", "engine", ...}
        self.last_error = ""
        self.working_engine = ""             # engine of the request in flight (status bar)
        self.last_engine = ""
        self.last_error_at = 0.0
        # VoiceStudio said it needs a restart (see restart_advice): when it first said
        # so (monotonic, 0 = it didn't / it works again) and whether it can't recover.
        self.stuck_since = 0.0
        self.stuck_hard = False
        # Called (on the request's thread) each time VoiceStudio asks for a restart.
        self.on_stuck: Callable[[], None] = lambda: None

    # ---- status (for the status light) ----
    @property
    def busy(self) -> bool:
        """A request is being made right now."""
        return self._busy

    @property
    def queued(self) -> int:
        """Requests waiting for their turn."""
        return len(self._waiting)

    def _error(self, text: str) -> TTSError:
        self.last_error, self.last_error_at = text, time.time()
        return TTSError(text)

    def stuck_for(self) -> float:
        """Seconds VoiceStudio has been asking for a restart (0 = it isn't)."""
        return time.monotonic() - self.stuck_since if self.stuck_since else 0.0

    def _note_answer(self, path: str, r: requests.Response) -> None:
        """Track whether VoiceStudio is stuck and needs a restart. Only speech that
        worked says it isn't any more."""
        if r.status_code == 200:
            if path == "/v1/audio/speech":
                self.stuck_since, self.stuck_hard = 0.0, False
            return
        advice = restart_advice(r.text)
        if not advice:
            return
        if not self.stuck_since:
            self.stuck_since = time.monotonic()
            applog.warn("voice", f"VoiceStudio asks for a restart ({advice})")
        self.stuck_hard = self.stuck_hard or advice == "now"
        try:
            self.on_stuck()
        except Exception as e:                   # never turn this into a second failure
            applog.error("voice", f"stuck handler failed: {e}")

    # ---- one request at a time ----
    # Three tiers: "line" (the line being read) goes first, then "bg" (the next line,
    # made ahead), then "idle" (voices and lines further ahead: only when nothing else
    # is waiting and idle_ok()).
    @contextlib.contextmanager
    def _tier_block(self, tier: str, urgent):
        old = getattr(self._local, "tier", None)
        self._local.tier = (tier, urgent)
        try:
            yield
        finally:
            self._local.tier = old

    def background(self, urgent: Callable[[], bool] | None = None):
        """Requests made inside this block (on this thread) wait for line requests. Once
        urgent() is true (the line being read waits for this very request) they go like
        a line."""
        return self._tier_block("bg", urgent)

    def idle(self, urgent: Callable[[], bool] | None = None):
        """Requests made inside this block wait until nothing else is waiting and
        idle_ok() is true. Once urgent() is true they go like a line."""
        return self._tier_block("idle", urgent)

    def _tier_now(self) -> str:
        return (getattr(self._local, "tier", None) or ("line", None))[0]

    @staticmethod
    def _rank(e: dict) -> int:
        if e["tier"] != "line" and e["urgent"] is not None:
            try:
                if e["urgent"]():
                    return 0
            except Exception:
                pass
        return _RANK[e["tier"]]

    def _must_wait(self, me: dict) -> bool:
        if self._busy:
            return True
        mine = self._rank(me)
        if mine == 2:
            try:
                if not self.idle_ok():
                    return True
            except Exception:
                pass
        if mine > 0 and self._line_holds > 0:
            return True                      # a line's request is on its way: it goes first
        return mine > 0 and any(self._rank(e) < mine for e in self._waiting if e is not me)

    @contextlib.contextmanager
    def line_coming(self):
        """A line is being prepared and its request comes in a moment: until then,
        next-line and quiet-time requests wait as if it were already waiting (else one
        takes the free slot in that moment and the line waits a whole request for it).
        A guess the line is waiting for still goes (it's urgent)."""
        with self._gate:
            self._line_holds += 1
        try:
            yield
        finally:
            with self._gate:
                self._line_holds -= 1
                self._gate.notify_all()

    @contextlib.contextmanager
    def cancel_when(self, stale):
        """Requests made inside this block (on this thread) leave the queue without being
        sent once stale() is true (e.g. their line was skipped): raises TTSCancelled."""
        old = getattr(self._local, "stale", None)
        self._local.stale = stale
        try:
            yield
        finally:
            self._local.stale = old

    @contextlib.contextmanager
    def when_sent(self, fn):
        """Requests made inside this block (on this thread) call fn() the moment they
        leave for VoiceStudio (their turn came), not while they wait for it."""
        old = getattr(self._local, "sent", None)
        self._local.sent = fn
        try:
            yield
        finally:
            self._local.sent = old

    def _check_stale(self) -> None:
        stale = getattr(self._local, "stale", None)
        try:
            gone = stale is not None and stale()
        except Exception:
            gone = False
        if gone:
            raise TTSCancelled("skipped")

    @contextlib.contextmanager
    def _turn(self):
        tier, urgent = getattr(self._local, "tier", None) or ("line", None)
        me = {"tier": tier, "urgent": urgent}
        self._check_stale()
        with self._gate:
            self._waiting.append(me)
            try:
                while self._must_wait(me):
                    self._gate.wait(0.1)          # wakes up to notice a skipped line
                    self._check_stale()
            finally:
                self._waiting.remove(me)
            self._busy = True
        try:
            yield
        finally:
            with self._gate:
                self._busy = False
                self._gate.notify_all()

    def _post(self, path: str, timeout: float, **kw) -> requests.Response:
        """POST in our turn; a 429 (VoiceStudio busy, e.g. with its own UI) is retried."""
        tier = self._tier_now()
        # Which engine this request runs on (shown in the status bar): /generate names
        # it; everything else is VoiceStudio's main engine (OmniVoice).
        form = kw.get("data") if isinstance(kw.get("data"), dict) else {}
        engine = engine_label(form.get("engine") if path == "/generate" else "")
        limit = BUSY_WAIT_BG if tier != "line" else BUSY_WAIT_FG
        start = time.monotonic()
        attempt = 0
        body = kw.get("json") or kw.get("data") or {}
        what = applog.short(body.get("input") or body.get("name") or "", 50)
        steps = body.get("num_step")
        label = {"bg": " (next line)", "idle": " (quiet time)"}.get(tier, "")
        desc = (f"{path}{label}"
                f"{f' {steps} steps' if steps else ''}  {what!r}")
        while True:
            try:
                with self._turn():
                    sent = time.monotonic()
                    note = getattr(self._local, "sent", None)
                    if note is not None:
                        try:
                            note()
                        except Exception:
                            pass
                    self.working_engine = engine
                    try:
                        r = self._session.post(self._url(path), headers=self._headers(),
                                               timeout=timeout, **kw)
                    finally:
                        self.working_engine = ""
                        self.last_engine = engine
            except TTSCancelled:
                applog.log("voice", f"dropped before sending (line skipped): {desc}")
                if profiling.ON:
                    profiling.event("req_dropped", path=path, tier=tier,
                                    waited=time.monotonic() - start)
                raise
            except requests.RequestException as e:
                self.mark_offline()
                applog.error("voice", f"unreachable: {e}  {desc}")
                raise self._error(f"VoiceStudio unreachable: {e}") from e
            took, waited = time.monotonic() - sent, sent - start
            if profiling.ON:
                profiling.event("req", path=path, tier=tier, chars=len(body.get("input") or ""),
                                steps=steps, waited=waited, took=took, status=r.status_code,
                                kb=len(r.content) // 1024, attempt=attempt,
                                sent_wall=time.time() - took)
            self._note_answer(path, r)
            if r.status_code == 200:
                applog.log("voice", f"{took:.2f}s{f' (waited {waited:.1f}s)' if waited > 0.05 else ''}"
                                    f"  {len(r.content) // 1024} KB  {desc}")
            elif r.status_code != 429:
                applog.warn("voice", f"HTTP {r.status_code} after {took:.2f}s  {desc}: "
                                     f"{applog.short(r.text, 120)}")
            if r.status_code != 429 or time.monotonic() - start >= limit:
                if r.status_code == 429:
                    applog.warn("voice", f"still busy (429) after {limit:.0f}s: {desc}")
                return r
            attempt += 1
            if attempt == 1:
                applog.log("voice", f"VoiceStudio busy (429), retrying: {desc}")
            time.sleep(min(1.5, 0.3 * attempt))

    def _headers(self) -> dict[str, str]:
        h = {}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def _url(self, path: str) -> str:
        return self.base_url + path

    def available(self) -> bool:
        now = time.monotonic()
        if now < self._ok_until:
            return self._ok
        t_h = time.monotonic()
        try:
            r = self._session.get(self._url("/health"), headers=self._headers(), timeout=2)
            self._ok = r.status_code < 500
            try:
                j = r.json()
                if isinstance(j, dict):
                    self.info = j
            except ValueError:
                pass
        except requests.RequestException:
            self._ok = False
        if profiling.ON:
            profiling.event("health", ms=(time.monotonic() - t_h) * 1000, ok=self._ok)
        if self._ok != getattr(self, "_logged_ok", None):      # log only the changes
            self._logged_ok = self._ok
            if self._ok:
                applog.log("voice", f"VoiceStudio online at {self.base_url} "
                                    f"({self.info.get('engine', '?')}, "
                                    f"{self.info.get('device', '?')})")
            else:
                applog.warn("voice", f"VoiceStudio offline ({self.base_url})")
        self._ok_until = now + (10 if self._ok else 3)
        return self._ok

    def available_nowait(self) -> bool:
        """The last known answer, never waiting on the network: an expired answer is
        refreshed in the background (callers on the UI thread use this)."""
        if time.monotonic() >= self._ok_until and not getattr(self, "_refreshing", False):
            self._refreshing = True

            def refresh():
                try:
                    self.available()
                finally:
                    self._refreshing = False
            threading.Thread(target=refresh, name="vs-health", daemon=True).start()
        return self._ok

    def cache_tag(self) -> tuple:
        """Engine-wide settings that change the audio: part of every cached line's key,
        so audio made before a Quality or model change is never reused after it."""
        return (self.model or "tts-1", self.num_step)

    def mark_offline(self) -> None:
        self._ok, self._ok_until = False, time.monotonic() + 3

    # ---- speech ----
    def synth(self, text: str, voice: str, speed: float = 1.0, *, instruct: str = "",
              seed: int | None = None, language: str = "", steps: int | None = None,
              guidance: float | None = None, **_opts) -> bytes:
        body: dict = {"model": self.model or "tts-1", "input": text, "voice": voice or "default",
                      "response_format": "wav"}
        if abs(speed - 1.0) > 1e-3:
            body["speed"] = round(speed, 2)
        if instruct:
            body["instruct"] = instruct
        if seed is not None:
            body["seed"] = int(seed)
        if language:
            body["language"] = language
        if steps or self.num_step:
            body["num_step"] = int(steps or self.num_step)
        if guidance is not None and abs(float(guidance) - 2.0) > 1e-6:
            body["guidance_scale"] = round(float(guidance), 3)   # server default is 2.0
        r = self._post("/v1/audio/speech", self.timeout, json=body)
        if r.status_code == 429:
            raise self._error("VoiceStudio HTTP 429: still busy (is something else using it?)")
        if r.status_code != 200:
            raise self._error(f"VoiceStudio HTTP {r.status_code}: {r.text[:300]}")
        if "json" in r.headers.get("content-type", "") or not r.content:
            raise self._error(f"VoiceStudio returned no audio: {r.text[:300]}")
        return r.content

    # ---- keeping the model in memory ----
    def model_loaded(self) -> bool | None:
        """Is VoiceStudio's speech model in memory? (GET /model/loaded: no GPU work, no
        request slot.) None when it can't be told."""
        try:
            r = self._session.get(self._url("/model/loaded"), headers=self._headers(),
                                  timeout=2)
            if r.status_code != 200:
                return None
            models = r.json().get("models")
        except (requests.RequestException, ValueError, AttributeError):
            return None
        if not isinstance(models, list):
            return None
        return any(isinstance(m, dict) and (m.get("is_active_engine") or m.get("id") == "tts")
                   for m in models)

    WARM_TEXT = "Hm."
    WARM_STEPS = 4

    def warm(self) -> bool:
        """Load the model back with one tiny request in quiet time (a line's request
        goes first); the audio is thrown away. VoiceStudio unloads its model ~15 min
        after loading it even while it's in use (its idle clock isn't moved by speech
        requests), and the reload (~6 s) would otherwise fall on a line."""
        try:
            with self.idle():
                self.synth(self.WARM_TEXT, "default", steps=self.WARM_STEPS)
            return True
        except (TTSError, TTSCancelled):
            return False

    # ---- profiles ----
    def profiles(self) -> list[dict]:
        """[{id, name, kind}] of the user's saved voices."""
        try:
            r = self._session.get(self._url("/profiles"), headers=self._headers(), timeout=5)
            r.raise_for_status()
            return [{"id": p.get("id"), "name": p.get("name") or p.get("id"),
                     "kind": p.get("kind", "")} for p in r.json() if p.get("id")]
        except (requests.RequestException, ValueError):
            return []

    def voices(self) -> list[str]:
        return ["default"] + [p["id"] for p in self.profiles()]

    def create_clone_profile(self, name: str, wav: bytes, ref_text: str,
                             language: str = "English") -> str:
        """Save a voice cloned from a reference clip. Every line spoken with it keeps
        the same voice (unlike designed voices, which vary from sentence to sentence)."""
        data = {"name": name, "kind": "clone", "ref_text": ref_text,
                "language": language or "Auto"}
        files = {"ref_audio": ("reference.wav", wav, "audio/wav")}
        r = self._post("/profiles", 120, data=data, files=files)
        if r.status_code != 200:
            raise self._error(f"Couldn't save voice: HTTP {r.status_code} {r.text[:200]}")
        pid = (r.json() or {}).get("id")
        if not pid:
            raise TTSError("VoiceStudio didn't return a profile id")
        return pid

    def delete_profile(self, profile_id: str) -> bool:
        try:
            r = self._session.delete(self._url(f"/profiles/{profile_id}"),
                                     headers=self._headers(), timeout=15)
            return r.status_code in (200, 204, 404)
        except requests.RequestException:
            return False

    def expression_tags(self) -> set[str]:
        """Tags like [laughter] the active engine can perform (empty if none)."""
        try:
            j = self._session.get(self._url("/engines/tts"), headers=self._headers(),
                                  timeout=5).json()
            act = next((b for b in j.get("backends", []) if b.get("id") == j.get("active")), {})
            return set((act.get("expression_caps") or {}).get("tags") or [])
        except (requests.RequestException, ValueError, AttributeError):
            return set()

    def describe(self, text: str) -> dict:
        """Free text ('old man, deep voice') -> {"attrs": {...}, "instruct": "..."}."""
        r = self._session.post(self._url("/design/describe"), json={"description": text},
                               headers=self._headers(), timeout=10)
        r.raise_for_status()
        return r.json()


if __name__ == "__main__":
    # Quick test: python -m app.tts.voicestudio "Hello there" ["female, young adult, high pitch"]
    from app.audio.player import Player

    text = sys.argv[1] if len(sys.argv) > 1 else "Hello! This is VN Reader."
    ins = sys.argv[2] if len(sys.argv) > 2 else ""
    eng = VoiceStudioEngine()
    print("available:", eng.available())
    print("profiles:", eng.profiles())
    t = time.time()
    wav = eng.synth(text, "default", instruct=ins, seed=42)
    print(f"synth {len(wav)} bytes in {time.time() - t:.1f}s")
    p = Player()
    p.play_bytes(wav)
    p.wait()
