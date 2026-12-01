"""Connect and walk in the distributed PTC pilot demonstration."""

import argparse
import json
import math

from distributed.connection import Connection


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7766)
    parser.add_argument("--timeout", type=float, default=8)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535 or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("Expected a valid port and positive finite timeout")
    connection = Connection(args.host, args.port, args.timeout)
    try:
        connection.open()
        print(
            f"Connected world={connection.world} instance={connection.instance} "
            f"session={connection.session} avatar={connection.avatar}",
            flush=True,
        )
        from distributed.graphical import NetworkGame

        game = NetworkGame(connection)
        try:
            game.run()
        finally:
            game.world.terrain.dataset.close()
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError) as error:
        parser.exit(1, f"Client failed: {error}\n")
    finally:
        connection.close()
        if connection.session is not None:
            print("Client metrics " + json.dumps(connection.stats()), flush=True)


if __name__ == "__main__":
    main()
