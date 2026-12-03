"""Serve the private pages on the tailnet only (PG-002).

A macOS launch agent runs the standard-library web server on 127.0.0.1, and
`tailscale serve` gives it an HTTPS address that only devices on the tailnet
can open. Never use `tailscale funnel`: the pages hold private grades.
"""

import json
import os
import plistlib
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


LOCAL_PORT = 8446
TAILNET_PORT = 8445
AGENT_LABEL = "com.matt.prospect-grades.site-server"


def agent_plist(site_dir):
    log = str(Path.home() / "Library" / "Logs" / "prospect-grades-site-server.log")
    return {
        "Label": AGENT_LABEL,
        "ProgramArguments": ["/usr/bin/python3", "-I", "-m", "http.server", str(LOCAL_PORT),
                             "--bind", "127.0.0.1", "--directory", str(site_dir)],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ProcessType": "Background",
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }


def ensure_local_server(site_dir, run=subprocess.run):
    """Install or refresh the launch agent that serves the site folder on 127.0.0.1."""
    if sys.platform != "darwin":
        raise SystemExit(f"serve-site installs a macOS launch agent. On this system, serve {site_dir} "
                         f"on 127.0.0.1:{LOCAL_PORT} and run `tailscale serve --bg --https={TAILNET_PORT} "
                         f"http://127.0.0.1:{LOCAL_PORT}`.")
    path = Path.home() / "Library" / "LaunchAgents" / f"{AGENT_LABEL}.plist"
    domain = f"gui/{os.getuid()}"
    wanted = agent_plist(site_dir)
    installed = plistlib.loads(path.read_bytes()) if path.exists() else None
    if installed != wanted:
        run(["launchctl", "bootout", f"{domain}/{AGENT_LABEL}"], check=False, capture_output=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(plistlib.dumps(wanted))
        run(["launchctl", "bootstrap", domain, str(path)], check=True)
    else:
        run(["launchctl", "kickstart", f"{domain}/{AGENT_LABEL}"], check=False, capture_output=True)


def wait_until_served(url, attempts=40):
    for _ in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.5)
    raise SystemExit(f"{url} does not answer. Read ~/Library/Logs/prospect-grades-site-server.log.")


def ensure_tailnet_proxy(run=subprocess.run):
    """Proxy HTTPS on the tailnet to the local server; return the tailnet address."""
    run(["tailscale", "serve", "--bg", f"--https={TAILNET_PORT}", f"http://127.0.0.1:{LOCAL_PORT}"],
        check=True, capture_output=True)
    status = json.loads(run(["tailscale", "status", "--json"], check=True, capture_output=True, text=True).stdout)
    return f"https://{status['Self']['DNSName'].rstrip('.')}:{TAILNET_PORT}/"


def serve(site_dir):
    ensure_local_server(site_dir)
    wait_until_served(f"http://127.0.0.1:{LOCAL_PORT}/")
    return ensure_tailnet_proxy()
