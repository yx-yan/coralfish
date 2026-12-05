"""`python -m app` starts the server. It refuses to listen on a public interface by default."""

from __future__ import annotations

import ipaddress
import os
import sys

import uvicorn

from app.config import Settings


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main() -> None:
    s = Settings()
    # CORALFISH_CONTAINER (or legacy RESEARCHOS_CONTAINER) allows non-loopback bind inside Docker.
    in_container = os.environ.get("CORALFISH_CONTAINER") == "1" or os.environ.get("RESEARCHOS_CONTAINER") == "1"
    if not _is_loopback(s.host) and not in_container:
        sys.exit(
            f"Refusing to bind to {s.host}: Coralfish has no authentication yet and must not be exposed "
            "to a network. Use 127.0.0.1, or run it in Docker where the port is published on 127.0.0.1 only."
        )
    uvicorn.run("app.main:create_app", factory=True, host=s.host, port=s.port, log_level="info")


if __name__ == "__main__":
    main()
