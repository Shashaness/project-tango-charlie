"""Connect and walk in the distributed PTC pilot demonstration."""

import argparse
import json
import math

from distributed.connection import Connection
from distributed.replica import MotionPublisher
from distributed.tls import RuntimeTLS


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tls-config", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7766)
    parser.add_argument("--timeout", type=float, default=8)
    parser.add_argument("--interpolation-ms", type=float, default=100)
    parser.add_argument("--sleep-linear", type=float, default=0.03)
    parser.add_argument("--sleep-angular", type=float, default=0.03)
    parser.add_argument("--sleep-settle", type=float, default=0.35)
    parser.add_argument("--sleep-refresh", type=float, default=1)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535 or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("Expected a valid port and positive finite timeout")
    if not 0 <= args.interpolation_ms <= 1000:
        parser.error("Interpolation delay must be 0 to 1000 ms")
    try:
        motion = MotionPublisher(
            args.sleep_linear, args.sleep_angular, args.sleep_settle, args.sleep_refresh
        )
    except ValueError as error:
        parser.error(str(error))
    try:
        tls = RuntimeTLS.load(args.tls_config, server=False)
        connection = Connection(args.host, args.port, args.timeout, tls=tls, motion=motion)
    except ValueError as error:
        parser.exit(1, f"Client configuration failed: {error}\n")
    try:
        from distributed.graphical import NetworkGame

        game = NetworkGame(connection, args.interpolation_ms)
        print(
            f"Connected world={connection.world} instance={connection.instance} "
            f"session={connection.session} avatar={connection.avatar}",
            flush=True,
        )
        try:
            game.run()
        finally:
            game.world.terrain.dataset.close()
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"Client failed: {error}\n")
    finally:
        connection.close()
        if connection.session is not None:
            print("Client metrics " + json.dumps(connection.stats()), flush=True)


if __name__ == "__main__":
    main()
