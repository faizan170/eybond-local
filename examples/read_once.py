"""Usage: python examples/read_once.py HOST_IP COLLECTOR_IP"""
import asyncio
import json
import sys

from eybond_local import EybondClient


async def main(host_ip, collector_ip):
    async with EybondClient(host_ip=host_ip, collector_ip=collector_ip) as client:
        print(json.dumps(await client.read(), indent=2))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    asyncio.run(main(*sys.argv[1:]))
