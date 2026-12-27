"""Run a local-only copy of Genie and open the browser once the API is ready."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler
import venv
import webbrowser

ROOT = Path(__file__).resolve().parent
HOME = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "TwiggyGenie"
ENV = HOME / "venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
HTTP = build_opener(ProxyHandler({}))

def ready(url):
    try:
        with HTTP.open(url + "/health", timeout=1) as response:
            info = json.load(response)
        return info.get("ok") and info.get("mcp") == "/mcp" and info.get("dishes") == 3000
    except (OSError, ValueError, AttributeError):
        return False

def launch():
    HOME.mkdir(parents=True, exist_ok=True)
    if not PYTHON.exists():
        print("Creating an isolated Python environment...", flush=True)
        venv.create(ENV, with_pip=True)
    req = ROOT / "requirements.txt"
    marker = ENV / "installed.txt"
    fingerprint = hashlib.sha256(req.read_bytes()).hexdigest()
    if not marker.exists() or marker.read_text() != fingerprint:
        print("Installing required packages from PyPI. The first run needs internet access.", flush=True)
        subprocess.run([str(PYTHON), "-m", "pip", "install", "-r", str(req)], check=True)
        marker.write_text(fingerprint)
    for port in range(8000, 8020):
        url = f"http://127.0.0.1:{port}"
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
                break
            except OSError:
                if ready(url):
                    print("Already running at", url)
                    webbrowser.open(url)
                    return
    else:
        raise RuntimeError("Ports 8000 through 8019 are occupied.")
    env = dict(os.environ, PORT=str(port), PUBLIC_URL=url, MCP_INTERNAL_URL=url+"/mcp",
               DATABASE_PATH=str(HOME/"twiggy.sqlite3"), PYTHONUTF8="1")
    process = subprocess.Popen([str(PYTHON), "run.py", "--host", "127.0.0.1", "--port", str(port)],
                               cwd=ROOT, env=env)
    try:
        for _ in range(120):
            if process.poll() is not None:
                raise RuntimeError("Startup failed. See the messages above.")
            if ready(url):
                print("Twiggy Genie is running at", url, flush=True)
                print("Keep this window open. Press Ctrl+C here to stop.", flush=True)
                webbrowser.open(url)
                process.wait()
                return
            time.sleep(.5)
        raise TimeoutError("The local API did not become ready in a minute.")
    except KeyboardInterrupt:
        print("Stopping Twiggy Genie.")
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait()

if __name__ == "__main__":
    launch()
