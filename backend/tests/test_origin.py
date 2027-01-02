"""Writes are accepted from the app's own pages only; the browser sends the page's origin."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    ("origin", "allowed"),
    [
        (None, True),  # not a browser: curl, the desktop app's health check
        ("http://testserver", True),
        ("http://127.0.0.1:5173", True),  # the Vite dev server (CORALFISH_CORS_ORIGINS)
        ("https://evil.example", False),
        ("null", False),  # a sandboxed frame or a local file
    ],
)
async def test_a_write_needs_the_apps_own_origin(h, origin: str | None, allowed: bool) -> None:
    headers = {"Origin": origin} if origin else {}
    probe = await h.client.post("/api/gateway/claude_code/probe", headers=headers)
    assert (probe.status_code != 403) is allowed
    assert (await h.client.get("/api/projects", headers=headers)).status_code == 200
