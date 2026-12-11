"""Print readings as newline-delimited JSON."""
import argparse
import asyncio
import json
import logging
import sys

from .client import EybondClient, watch


def parser():
    p = argparse.ArgumentParser(description="Read a compatible Eybond logger locally")
    p.add_argument("--host-ip", required=True, help="LAN IPv4 of this computer")
    p.add_argument("--collector-ip", required=True, help="LAN IPv4 of the logger")
    p.add_argument("--device-code", type=int, default=2452, help="Eybond tunnel code (default: 2452)")
    p.add_argument("--device-address", type=int, default=1, help="Inverter address (default: 1)")
    p.add_argument("--port", type=int, default=8899, help="Local TCP callback port")
    p.add_argument("--udp-port", type=int, default=58899, help="Logger UDP callback-request port")
    p.add_argument("--timeout", type=float, default=45, help="Connection and discovery timeout in seconds")
    p.add_argument("--interval", type=float, default=20, help="Seconds between snapshots (minimum: 5)")
    p.add_argument("--once", action="store_true", help="Print one snapshot and exit")
    p.add_argument("--verbose", action="store_true", help="Enable debug logs on stderr")
    return p


async def run(args):
    options = dict(host_ip=args.host_ip, collector_ip=args.collector_ip, port=args.port,
                   udp_port=args.udp_port, device_code=args.device_code,
                   device_address=args.device_address, timeout=args.timeout)
    if args.once:
        async with EybondClient(**options) as client:
            print(json.dumps(await client.read(), allow_nan=False), flush=True)
    else:
        async for reading in watch(interval=args.interval, **options):
            print(json.dumps(reading, allow_nan=False), flush=True)


def main():
    args = parser().parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING,
                        format="%(levelname)s: %(message)s", stream=sys.stderr)
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        logging.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
