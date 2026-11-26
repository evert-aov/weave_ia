"""Arranque local y Docker del servicio IA con el puerto predeterminado de Weave."""

import argparse
import os

import uvicorn


def main() -> None:
    """Inicia ASGI y admite recarga y sobrescrituras explícitas por CLI/entorno."""
    parser = argparse.ArgumentParser(description="Weave IA (puerto 5002)")
    parser.add_argument("--host", default=os.environ.get("UVICORN_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("UVICORN_PORT", "5002")))
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port debe estar entre 1 y 65535")
    uvicorn.run("app.main:create_app", factory=True, host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
