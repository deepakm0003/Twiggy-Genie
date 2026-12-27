from pathlib import Path
import os
ROOT = Path(__file__).resolve().parent.parent
# Tiny .env loader; deployment environment always wins.
if (ROOT / ".env").exists():
    for line in (ROOT / ".env").read_text().splitlines():
        if line and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
PORT = int(os.getenv("PORT", "8000"))
DB_PATH = os.getenv("DATABASE_PATH", str(ROOT / "twiggy.sqlite3"))
PUBLIC_URL = (os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or f"http://localhost:{PORT}").rstrip("/")
MCP_INTERNAL_URL = os.getenv("MCP_INTERNAL_URL", f"http://127.0.0.1:{PORT}/mcp")
STAGE_SECONDS = max(5, int(os.getenv("ORDER_STAGE_SECONDS", "12")))
DATA = ROOT / "data" / "twiggy_genie_v1"
