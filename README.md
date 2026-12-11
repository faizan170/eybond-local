# eybond-local

A small Python library and command-line tool for reading compatible solar
inverters through an Eybond-compatible Wi-Fi collector on your local network.
No Home Assistant or cloud account is required. The public API sends read-only
queries; it does not change inverter settings.

**Status: early release.** The underlying connection and live telemetry were
tested with a MaxPower Suntronic PV 7000 Pro and an Eybond-compatible logger.
Other collector firmware, inverter models and protocols need their own testing;
the project currently targets the PI17/PI18 protocol family. Daily energy is
an optional documented query and has not yet been verified on that inverter.
Compare reported values against your own inverter before relying on them.

## How it connects

1. The library starts a TCP listener on the computer running it.
2. It asks the logger over UDP to connect back to that listener.
3. It identifies the inverter and sends read-only queries through the logger.

The collector and computer need private LAN IPv4 addresses that can reach
each other. The default callback uses TCP **8899** on the computer and UDP
**58899** on the collector. Allow these through the relevant host/VLAN
firewalls. Do not expose either port to the internet.

Most collectors maintain one local session. Use only one instance at a time:
another local integration or script can take over the connection. Redirecting
the logger may interrupt its vendor-cloud connection, uploads, or cloud
controls. Whether and when cloud access resumes after stopping depends on the
collector firmware. Keep a known way to restore the vendor setup before trying.

## Install

Requires Python 3.11 or newer. Install the package from PyPI:

```bash
python -m pip install eybond-local
```

The core package has no third-party runtime dependencies. For the optional
HTTP and MQTT examples, install `eybond-local[examples]` instead.

To develop from a clone, create and activate a virtual environment, then run
`python -m pip install -e ".[test]"` from the repository directory.

## Command line

Replace both example addresses: `--host-ip` is the LAN address of the computer
running the tool, and `--collector-ip` is the logger's address.

```bash
eybond-local --host-ip 192.168.1.10 --collector-ip 192.168.1.50 --once
```

For continuous newline-delimited JSON, omit `--once` and optionally set the
polling interval:

```bash
eybond-local --host-ip 192.168.1.10 --collector-ip 192.168.1.50 --interval 20
```

Logs go to stderr; readings go to stdout. Stop with Ctrl+C. The default tunnel
code is `2452` and inverter address is `1`; use `--device-code` or
`--device-address` only if your setup uses different values. See
`eybond-local --help` for connection and port options. Code `2452` is the
Eybond tunnel code, not necessarily your cloud device-family code.

Example output (illustrative):

```json
{"timestamp":"2026-06-01T08:30:00+00:00","values":{"grid_voltage_v":230.4,"battery_voltage_v":51.2,"battery_soc_percent":75,"pv1_power_w":1200,"output_active_power_w":850,"energy_today_wh":4200,"energy_today_date":"2026-06-01"}}
```

Fields vary by device; unavailable fields are omitted. The snapshot timestamp
is UTC and refers to the live status query. Total and daily energy are polled
less frequently; `energy_total_updated_at` and `energy_today_updated_at`, when
present, show when each energy value was last read. Daily energy is reported
in Wh; divide by 1,000 for kWh. The computer's local date must match the
inverter's calendar date for the daily-energy query. An unsupported or invalid
optional query is omitted and retried later; no energy total is fabricated.

## Python API

```python
import asyncio
from eybond_local import EybondClient

async def main():
    async with EybondClient(host_ip="192.168.1.10", collector_ip="192.168.1.50") as client:
        reading = await client.read()
        print(reading["values"].get("grid_voltage_v"))

asyncio.run(main())
```

`watch(...)` is an async iterator that reconnects on transport errors:

```python
import asyncio
from eybond_local import watch

async def main():
    async for reading in watch(host_ip="192.168.1.10", collector_ip="192.168.1.50", interval=20):
        print(reading)

asyncio.run(main())
```

See [`examples/`](https://github.com/faizan170/eybond-local/tree/main/examples) for complete one-shot, continuous, CSV, localhost
HTTP, and MQTT examples. Run only one example at a time against a collector.
The HTTP example is a minimal development example, bound to localhost; add
authentication and an appropriate production server before exposing an API.

## Troubleshooting

- **No callback:** verify both IP addresses, firewall rules and Wi-Fi client
  isolation. The host IP must be reachable by the collector, not `127.0.0.1`.
- **Connection drops:** stop other local integrations; only one may own the
  collector. The logger or inverter may also need a longer polling interval.
- **Some values are missing:** inverter commands and layouts vary by model.
  Missing values are not replaced by zero.
- **Daily value missing:** the inverter may not support the `ED` query or its
  calendar date may differ. Check warnings and compare with the vendor app.
- **Bad CRC or timeout:** readings that fail validation are rejected. The
  continuous monitor reconnects; do not treat old readings as fresh.

Before sharing logs, remove device identifiers, local addresses and credentials.

## Development

```bash
python -m pip install -e ".[test]"
python -m pytest
```

Protocol code is adapted from [ha-dessmonitor](https://github.com/andreas-glaser/ha-dessmonitor).
See [THIRD_PARTY.md](https://github.com/faizan170/eybond-local/blob/main/THIRD_PARTY.md) and [LICENSE](https://github.com/faizan170/eybond-local/blob/main/LICENSE).
