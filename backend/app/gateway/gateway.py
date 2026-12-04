"""Local Agent Gateway: detection, enablement, billing guard, quota state, probes and sessions.

An adapter is *enabled* only when every check passes:

1. the CLI is installed and answers `--version`;
2. the vendor's compliance verdict for this deployment is "allowed" (compliance.py);
3. the deployment is personal (loopback only, RESEARCHOS_DEPLOYMENT=personal);
4. the CLI reports a subscription login (an API-key login would bill per token);
5. a real minimal probe passed on this machine (`probe()`, started by a human);
6. extra (paid) usage is known to be off, or the human confirmed it may stay on.

Before every call the last known plan state is checked as well, so an exhausted plan pauses the
workflow without starting a process. The gateway never reads, stores or forwards credentials: it
only runs the vendors' own status commands and reads the selected auth *type*.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from dataclasses import asdict
from pathlib import Path
from typing import Any

from app.config import Settings
from app.gateway.antigravity_cli import AntigravityCLIAdapter
from app.gateway.base import CLIAdapter, Detection
from app.gateway.claude_code import SAFE_OVERAGE, ClaudeCodeAdapter
from app.gateway.codex_cli import CodexCLIAdapter
from app.gateway.compliance import CHECKED_ON, COMPLIANCE, verdict
from app.gateway.gemini_cli import GeminiCLIAdapter
from app.gateway.process import ProcessError, run_capture
from app.providers.base import ChatTurn, GatewayBlocked, ModelRequest, ProviderError

log = logging.getLogger("researchos.gateway")

DETECT_TTL_S = 60.0
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
PROBE_PROMPT = "Reply with exactly the word PONG and nothing else."


class SessionTracker:
    """CLI processes that are running now, and the most recent finished runs (in memory)."""

    def __init__(self) -> None:
        self.active: dict[int, dict[str, Any]] = {}
        self.recent: deque[dict[str, Any]] = deque(maxlen=50)

    def started(self, adapter: str, pid: int | None, model: str | None) -> None:
        if pid is not None:
            self.active[pid] = {
                "adapter": adapter,
                "pid": pid,
                "model": model,
                "session_id": None,
                "started": time.time(),
            }

    def update(self, pid: int | None, session_id: str) -> None:
        if pid in self.active:
            self.active[pid]["session_id"] = session_id

    def ended(self, pid: int | None) -> None:
        self.active.pop(pid, None)  # type: ignore[arg-type]


class AgentGateway:
    def __init__(self, settings: Settings, adapters: dict[str, CLIAdapter] | None = None):
        self.settings = settings
        self.state_path: Path = settings.data_dir / "gateway.json"
        self.state: dict[str, Any] = self._load()
        self.sessions = SessionTracker()
        self.adapters: dict[str, CLIAdapter] = adapters or {
            "claude_code": ClaudeCodeAdapter(self, settings.claude_bin),
            "codex_cli": CodexCLIAdapter(self, settings.codex_bin),
            "gemini_cli": GeminiCLIAdapter(self, settings.gemini_bin),
            "antigravity_cli": AntigravityCLIAdapter(self, settings.antigravity_bin),
        }
        self._detections: dict[str, Detection] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._probing: set[str] = set()
        self._enabled_cache: dict[str, bool] = {}

    # ---- persistence --------------------------------------------------------------------------
    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.state_path.read_text())
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {}

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, sort_keys=True))
        tmp.replace(self.state_path)

    def _bucket(self, name: str) -> dict[str, Any]:
        return self.state.setdefault(name, {})

    # ---- deployment ---------------------------------------------------------------------------
    @property
    def deployment(self) -> str:
        if self.settings.deployment != "personal" or self.settings.host not in LOOPBACK:
            return "shared"
        return "personal"

    # ---- detection ----------------------------------------------------------------------------
    async def detect(self, adapter_id: str, *, force: bool = False) -> Detection:
        a = self._adapter(adapter_id)
        lock = self._locks.setdefault(adapter_id, asyncio.Lock())
        async with lock:
            cached = self._detections.get(adapter_id)
            if cached and not force and time.time() - cached.checked_at < DETECT_TTL_S:
                return cached
            det = Detection(checked_at=time.time())
            path = a.which()
            if path is None:
                det.error = f"`{a.binary}` was not found on PATH."
            else:
                det.path = path
                try:
                    rc, out = await run_capture(a.version_argv(path))
                    det.installed = rc == 0
                    det.version = out.strip().splitlines()[0][:120] if out.strip() else None
                    if det.installed:
                        det.auth = await a.detect_auth(path)
                    else:
                        det.error = f"`{a.binary} --version` exited with code {rc}."
                except ProcessError as e:
                    det.error = str(e)
            self._detections[adapter_id] = det
            self._enabled_cache[adapter_id] = self._evaluate(adapter_id, det)[0]
            return det

    async def detect_all(self, *, force: bool = False) -> None:
        await asyncio.gather(*(self.detect(i, force=force) for i in self.adapters), return_exceptions=True)

    # ---- enablement ---------------------------------------------------------------------------
    def _evaluate(self, adapter_id: str, det: Detection, *, for_probe: bool = False) -> tuple[bool, str, str]:
        """Return (enabled, reason, block kind). The first failing check is the reason."""
        a = self.adapters[adapter_id]
        if not det.installed:
            return False, det.error or f"{a.label} is not installed.", "disabled"
        v = verdict(adapter_id, self.deployment)
        if v != "allowed":
            if self.deployment != "personal":
                return False, "Subscription CLIs are only allowed in a personal, loopback-only deployment.", "disabled"
            return False, f"Authorization for this use is {v} (see docs/provider-compatibility.md).", "disabled"
        if det.auth.billing == "api":
            return False, det.auth.detail + " Subscription Mode never uses per-token billing.", "billing"
        if det.auth.logged_in is False:
            return False, det.auth.detail, "auth"
        if det.auth.billing != "subscription":
            return False, f"Billing route unknown: {det.auth.detail}", "billing"
        if for_probe:
            return True, "", ""
        probe = self._bucket("probes").get(adapter_id)
        if not probe or not probe.get("ok"):
            return False, "Not verified on this machine yet. Run the verification probe in Settings.", "disabled"
        if not self.billing_confirmed(adapter_id):
            return False, self.billing_reason(adapter_id), "billing"
        return True, "", ""

    def cached_enabled(self, adapter_id: str) -> bool:
        return self._enabled_cache.get(adapter_id, False)

    async def require_usable(self, adapter_id: str) -> str:
        """Raise GatewayBlocked unless the adapter may run now. Returns the executable path."""
        det = await self.detect(adapter_id)
        ok, reason, kind = self._evaluate(adapter_id, det, for_probe=adapter_id in self._probing)
        if not ok:
            raise GatewayBlocked(kind or "disabled", f"{self.adapters[adapter_id].label}: {reason}")  # type: ignore[arg-type]
        q = self._bucket("quota").get(adapter_id) or {}
        resets = q.get("resetsAt")
        if q.get("status") == "rejected" and isinstance(resets, int | float) and resets > time.time():
            raise GatewayBlocked(
                "quota",
                f"{self.adapters[adapter_id].label}: plan limit reached; it resets at "
                f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(resets))}.",
                resets_at=int(resets),
            )
        assert det.path is not None
        return det.path

    async def usable(self, adapter_id: str) -> tuple[bool, str]:
        """For routing: can calls go to this adapter now? (No process is started.)"""
        if adapter_id not in self.adapters:
            return False, f"Unknown CLI adapter '{adapter_id}'."
        det = await self.detect(adapter_id)
        ok, reason, _ = self._evaluate(adapter_id, det)
        return ok, reason

    # ---- billing and quota --------------------------------------------------------------------
    def record_quota(self, adapter_id: str, info: dict[str, Any]) -> None:
        self._bucket("quota")[adapter_id] = {**info, "recorded_at": int(time.time())}
        self._save()

    def billing_confirmed(self, adapter_id: str) -> bool:
        """True when extra usage is known to be off, or the human accepted that it may stay on."""
        q = self._bucket("quota").get(adapter_id) or {}
        if q.get("overageStatus") in SAFE_OVERAGE and not q.get("isUsingOverage"):
            return True
        return self.extra_usage_acknowledged(adapter_id)

    def billing_reason(self, adapter_id: str) -> str:
        q = self._bucket("quota").get(adapter_id)
        if not q:
            return (
                "This CLI does not report whether extra (paid) usage is enabled. Check your plan settings, "
                "then confirm in Settings that no extra credits will be bought automatically."
            )
        return (
            f"Extra usage status is {q.get('overageStatus')!r}. Turn extra usage off with the vendor, or confirm "
            "in Settings that ResearchOS may run while it is on (it still stops when extra usage is used)."
        )

    def extra_usage_acknowledged(self, adapter_id: str) -> bool:
        return adapter_id in self._probing or bool(self._bucket("extra_usage_ack").get(adapter_id))

    def acknowledge_extra_usage(self, adapter_id: str, value: bool) -> None:
        self._adapter(adapter_id)
        self._bucket("extra_usage_ack")[adapter_id] = bool(value)
        self._save()
        self._refresh_enabled(adapter_id)

    def record_run(
        self, adapter_id: str, *, ok: bool, seconds: float, session_id: str | None = None, error: str | None = None
    ) -> None:
        self.sessions.recent.appendleft(
            {
                "adapter": adapter_id,
                "ok": ok,
                "seconds": round(seconds, 1),
                "session_id": session_id,
                "error": (error or "")[:300] or None,
                "finished": int(time.time()),
            }
        )

    # ---- probe --------------------------------------------------------------------------------
    async def probe(self, adapter_id: str, model: str | None = None) -> dict[str, Any]:
        """One real minimal call through the adapter. Started only by a human (API or script)."""
        a = self._adapter(adapter_id)
        det = await self.detect(adapter_id, force=True)
        ok, reason, _ = self._evaluate(adapter_id, det, for_probe=True)
        result: dict[str, Any] = {"ok": False, "at": int(time.time()), "version": det.version, "detail": reason}
        if ok:
            self._probing.add(adapter_id)
            text = ""
            t0 = time.monotonic()
            try:
                req = ModelRequest(
                    system="You are a connectivity probe.",
                    messages=[ChatTurn("user", PROBE_PROMPT)],
                    model=model or a.probe_model,
                )
                async with asyncio.timeout(180):
                    async for ev in a.stream(req):
                        if ev.type == "delta":
                            text += ev.text
                result["ok"] = "PONG" in text.upper()
                result["detail"] = f"Replied {text.strip()[:40]!r} in {time.monotonic() - t0:.1f} s."
            except (ProviderError, TimeoutError) as e:
                result["detail"] = str(e) or "Timed out."
            finally:
                self._probing.discard(adapter_id)
        self._bucket("probes")[adapter_id] = result
        self._save()
        self._refresh_enabled(adapter_id)
        return result

    # ---- reporting ----------------------------------------------------------------------------
    def _refresh_enabled(self, adapter_id: str) -> None:
        det = self._detections.get(adapter_id)
        if det is not None:
            self._enabled_cache[adapter_id] = self._evaluate(adapter_id, det)[0]

    async def status(self, *, force: bool = False) -> list[dict[str, Any]]:
        await self.detect_all(force=force)
        out = []
        for aid, a in self.adapters.items():
            det = self._detections.get(aid) or Detection()
            enabled, reason, _ = self._evaluate(aid, det)
            c = COMPLIANCE.get(aid)
            q = self._bucket("quota").get(aid)
            out.append(
                {
                    "id": aid,
                    "label": a.label,
                    "web_app": a.web_app,
                    "installed": det.installed,
                    "path": det.path,
                    "version": det.version,
                    "auth": asdict(det.auth),
                    "compliance": {
                        "verdict": verdict(aid, self.deployment),
                        "summary": c.summary if c else "",
                        "sources": c.sources if c else [],
                        "checked_on": CHECKED_ON,
                    },
                    "probe": self._bucket("probes").get(aid),
                    # None means the CLI has not reported its plan state: shown as "Unknown".
                    "quota": _quota_view(q),
                    "billing_confirmed": self.billing_confirmed(aid),
                    "extra_usage_acknowledged": bool(self._bucket("extra_usage_ack").get(aid)),
                    "enabled": enabled,
                    "reason": reason,
                }
            )
        return out

    def session_view(self) -> dict[str, Any]:
        return {"active": list(self.sessions.active.values()), "recent": list(self.sessions.recent)}

    def _adapter(self, adapter_id: str) -> CLIAdapter:
        a = self.adapters.get(adapter_id)
        if a is None:
            raise ProviderError(f"Unknown CLI adapter '{adapter_id}'.", retryable=False)
        return a


def _quota_view(q: dict[str, Any] | None) -> dict[str, Any] | None:
    if not q:
        return None
    windows = {}
    for name, w in (q.get("unifiedWindows") or {}).items():
        if isinstance(w, dict):
            windows[name] = {
                "utilization": w.get("utilization"),
                "resets_at": w.get("resetsAt"),
                "status": w.get("status"),
            }
    return {
        "status": q.get("status"),
        "resets_at": q.get("resetsAt"),
        "window": q.get("rateLimitType"),
        "overage_status": q.get("overageStatus"),
        "using_overage": q.get("isUsingOverage"),
        "windows": windows,
        "recorded_at": q.get("recorded_at"),
    }
