"""Start the headless PTC world coordinator."""

import argparse
import asyncio
import logging
import sqlite3

from distributed.access import AccessStore
from distributed.limits import Limits
from distributed.protocol import ProtocolError, identifier
from distributed.server import serve
from distributed.telemetry import LOG as SECURITY_LOG
from distributed.telemetry import configure_operational
from distributed.tls import RuntimeTLS


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tls-config", required=True)
    parser.add_argument("--identity-store", required=True)
    parser.add_argument("--limits-config")
    parser.add_argument("--security-log")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7766)
    parser.add_argument("--world", default="tango_charlie", help="Demo world identifier")
    parser.add_argument(
        "--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=args.log_level, format="%(levelname)s %(message)s")
    sink = None
    try:
        identifier(args.world)
        if not 0 <= args.port <= 65535:
            raise ValueError("Port must be between 0 and 65535")
        sink = configure_operational(args.security_log)
        tls = RuntimeTLS.load(args.tls_config, server=True)
        access = AccessStore(args.identity_store, tls.environment)
        asyncio.run(
            serve(
                args.bind,
                args.port,
                args.world,
                tls,
                access,
                Limits.load(args.limits_config),
                operational_sink=sink,
            )
        )
    except (OSError, ValueError, ProtocolError, sqlite3.Error) as error:
        parser.exit(1, f"Server startup failed: {error}\n")
    finally:
        if sink is not None:
            SECURITY_LOG.removeHandler(sink)
            SECURITY_LOG.propagate = True
            sink.finish()


if __name__ == "__main__":
    main()
