"""Start the headless PTC world coordinator."""

import argparse
import asyncio
import logging

from distributed.protocol import ProtocolError, identifier
from distributed.server import serve


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7766)
    parser.add_argument("--world", default="tango_charlie", help="Demo world identifier")
    parser.add_argument(
        "--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=args.log_level, format="%(levelname)s %(message)s")
    try:
        identifier(args.world)
        if not 0 <= args.port <= 65535:
            raise ValueError("Port must be between 0 and 65535")
        asyncio.run(serve(args.bind, args.port, args.world))
    except (OSError, ValueError, ProtocolError) as error:
        parser.exit(1, f"Server startup failed: {error}\n")


if __name__ == "__main__":
    main()
