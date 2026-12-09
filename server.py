"""Start the headless PTC world coordinator."""

import argparse
import asyncio
import logging
import sqlite3
from contextlib import ExitStack

from distributed.access import AccessStore
from distributed.checkpoints import Checkpoints
from distributed.conversation import DEFAULT_REACH
from distributed.limits import Limits
from distributed.protocol import ProtocolError, identifier
from distributed.server import serve
from distributed.telemetry import LOG as SECURITY_LOG
from distributed.telemetry import configure_operational
from distributed.tls import RuntimeTLS


def main(argv=None, *, spawn_overrides=None, recovered_spawns=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tls-config", required=True)
    parser.add_argument("--identity-store", required=True)
    parser.add_argument("--limits-config")
    parser.add_argument("--security-log")
    parser.add_argument("--runtime-security", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--runtime-recovery", action="store_true")
    parser.add_argument("--checkpoint-store")
    parser.add_argument("--initialize-checkpoint-store", action="store_true")
    parser.add_argument("--location-checkpoint-seconds", type=float, default=60)
    parser.add_argument("--telemetry-checkpoint-seconds", type=float, default=60)
    parser.add_argument("--talk-distance", type=float, default=DEFAULT_REACH)
    parser.add_argument("--conversation-context", type=int, default=12)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7766)
    parser.add_argument("--world", default="tango_charlie", help="Demo world identifier")
    parser.add_argument(
        "--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO"
    )
    args = parser.parse_args(argv)
    if args.initialize_checkpoint_store and not args.checkpoint_store:
        parser.error("--initialize-checkpoint-store requires --checkpoint-store")
    logging.basicConfig(level=args.log_level, format="%(levelname)s %(message)s")
    sink = None
    try:
        identifier(args.world)
        if not 0 <= args.port <= 65535:
            raise ValueError("Port must be between 0 and 65535")
        sink = configure_operational(args.security_log)
        with ExitStack() as databases:
            tls = RuntimeTLS.load(args.tls_config, server=True, persistent=True)
            databases.callback(tls.lifecycle.close)
            access = AccessStore(
                args.identity_store,
                tls.environment,
                persistent=True,
                runtime_security=True,
            )
            databases.callback(access.close)
            checkpoints = None
            if args.checkpoint_store:
                checkpoints = Checkpoints(
                    access,
                    args.checkpoint_store,
                    initialize=args.initialize_checkpoint_store,
                    location_seconds=args.location_checkpoint_seconds,
                    metrics_seconds=args.telemetry_checkpoint_seconds,
                )
            asyncio.run(
                serve(
                    args.bind,
                    args.port,
                    args.world,
                    tls,
                    access,
                    Limits.load(args.limits_config),
                    operational_sink=sink,
                    recovery=args.runtime_recovery or checkpoints is not None,
                    checkpoints=checkpoints,
                    spawn_overrides=spawn_overrides,
                    recovered_spawns=recovered_spawns,
                    talk_distance=args.talk_distance,
                    conversation_context=args.conversation_context,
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
