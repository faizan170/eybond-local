"""Usage: python examples/monitor.py HOST_IP COLLECTOR_IP"""
import asyncio
import json
import sys

from eybond_local import watch


async def main(host_ip, collector_ip):
    async for snapshot in watch(host_ip=host_ip, collector_ip=collector_ip, interval=20):
        print(json.dumps(snapshot), flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    try:
        asyncio.run(main(*sys.argv[1:]))
    except KeyboardInterrupt:
        pass
