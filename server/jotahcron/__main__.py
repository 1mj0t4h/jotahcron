from __future__ import annotations

import argparse
import logging
import sys

import uvicorn

from .app import create_app
from .config import load_config


class NoFrameDumps(logging.Filter):

    def filter(self, record: logging.LogRecord) -> bool:
        return record.msg not in ("< %s", "> %s")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="jotahcron", description="Servidor local de jotahcron.")
    parser.add_argument("--host", help="interfaz de escucha (por defecto, config.server.host)")
    parser.add_argument("--port", type=int, help="puerto (por defecto, config.server.port)")
    parser.add_argument("--no-warmup", action="store_true", help="no precalentar el modelo al arrancar")
    parser.add_argument("--log-level", default="info", choices=["critical", "error", "warning", "info", "debug"])
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    verbose = args.log_level == "debug"
    if not verbose:
        logging.getLogger("httpx").setLevel(logging.WARNING)
    for name in ("uvicorn.error", "websockets.server"):
        logging.getLogger(name).addFilter(NoFrameDumps())

    cfg = load_config()
    host = args.host or str(cfg.get("server.host", "127.0.0.1"))
    port = args.port or int(cfg.get("server.port", 8765))
    uvicorn.run(create_app(cfg, warmup=not args.no_warmup), host=host, port=port, log_level=args.log_level,
                access_log=verbose)


if __name__ == "__main__":
    main()
