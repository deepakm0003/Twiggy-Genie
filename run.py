"""Launch the service. CLI flags take precedence over environment defaults."""
import argparse
import os
import uvicorn

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--strictPort", action="store_true", help="Uvicorn already fails if the port is in use")
    args = parser.parse_args()
    if args.port is not None:
        os.environ["PORT"] = str(args.port)
    from app.config import PORT
    uvicorn.run("app.main:app", host=args.host, port=PORT)
