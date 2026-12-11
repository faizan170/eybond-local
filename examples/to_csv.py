"""Usage: python examples/to_csv.py HOST_IP COLLECTOR_IP OUTPUT.csv"""
import asyncio
import csv
import sys
from pathlib import Path

from eybond_local import watch

FIELDS = ("timestamp", "grid_voltage_v", "battery_voltage_v", "battery_soc_percent",
          "pv1_power_w", "pv2_power_w", "output_active_power_w", "energy_today_wh")


async def main(host_ip, collector_ip, output):
    path = Path(output)
    async for snapshot in watch(host_ip=host_ip, collector_ip=collector_ip, interval=20):
        needs_header = not path.exists() or path.stat().st_size == 0
        with path.open("a", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=FIELDS, extrasaction="ignore")
            if needs_header:
                writer.writeheader()
            writer.writerow({"timestamp": snapshot["timestamp"], **snapshot["values"]})


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    try:
        asyncio.run(main(*sys.argv[1:]))
    except KeyboardInterrupt:
        pass
