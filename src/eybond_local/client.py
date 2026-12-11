"""A small read-only client for PI17/PI18 Eybond collectors."""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import time
from datetime import date, datetime, timezone
from typing import Any, AsyncIterator

from ._protocol.announcer import CollectorAnnouncer
from ._protocol.discovery import discover_p17, query_p17
from ._protocol.profile import CommandNotSupported
from ._protocol.protocol import ProtocolError
from ._protocol.server import CollectorServer
from ._protocol.network import normalize_local_ipv4

logger = logging.getLogger(__name__)

# The protocol decoder scales each field; these names make units explicit.
_FIELDS = {
    "Grid Voltage": "grid_voltage_v", "Grid Frequency": "grid_frequency_hz",
    "Output Voltage": "output_voltage_v", "Output Frequency": "output_frequency_hz",
    "Output Active Power": "output_active_power_w", "Output Apparent Power": "output_apparent_power_va",
    "Load Percent": "load_percent", "Battery Voltage": "battery_voltage_v",
    "Battery Charging Current": "battery_charging_current_a",
    "Battery Discharge Current": "battery_discharge_current_a", "State of Charge": "battery_soc_percent",
    "Inverter Heat Sink Temperature": "inverter_temperature_c", "PV1 Charger Power": "pv1_power_w",
    "PV2 Charger Power": "pv2_power_w", "PV1 Voltage": "pv1_voltage_v", "PV2 Voltage": "pv2_voltage_v",
    "Operating mode": "operating_mode", "Energy Total": "energy_total_kwh",
    "Energy Today": "energy_today_wh", "Energy Today Date": "energy_today_date",
}


class EybondClient:
    """Connect to one logger; public methods issue read-only inverter queries.

    Host and collector IPs must be private IPv4 addresses. The host must be
    reachable from the collector; ``127.0.0.1`` is not a suitable host IP.
    """

    def __init__(self, *, host_ip: str, collector_ip: str, port: int = 8899,
                 udp_port: int = 58899, device_code: int = 2452,
                 device_address: int = 1, timeout: float = 45.0):
        if not 1 <= device_address <= 247:
            raise ValueError("device_address must be between 1 and 247")
        if not 1 <= device_code <= 65535:
            raise ValueError("device_code must be between 1 and 65535")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.host_ip = normalize_local_ipv4(host_ip)
        self.collector_ip = normalize_local_ipv4(collector_ip)
        if ipaddress.ip_address(self.host_ip).is_loopback or ipaddress.ip_address(self.collector_ip).is_loopback:
            raise ValueError("host_ip and collector_ip must be reachable LAN addresses")
        self.port, self.udp_port, self.device_code = port, udp_port, device_code
        self.device_address, self.timeout = device_address, timeout
        self._server: CollectorServer | None = None
        self._announcer: CollectorAnnouncer | None = None
        self._device = None
        self._protocol_id = None
        self._slow: dict[str, Any] = {}
        self._slow_due = {"ET": 0.0, "ED": 0.0}
        self._energy_day = None
        self._read_lock = asyncio.Lock()

    async def __aenter__(self) -> EybondClient:
        await self.connect()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def connect(self) -> None:
        """Start the listener, request a callback and identify the inverter."""
        if self._server is not None:
            raise RuntimeError("client is already connected or connecting")
        ready = asyncio.get_running_loop().create_future()

        async def on_ready(identity: Any) -> None:
            if not ready.done():
                ready.set_result(identity)

        self._server = CollectorServer(host=self.host_ip, port=self.port,
                                       allowed_peer_ip=self.collector_ip, on_ready=on_ready)
        try:
            self._announcer = CollectorAnnouncer(server_ip=self.host_ip, server_port=self.port,
                                                 collector_ip=self.collector_ip, collector_udp_port=self.udp_port)
            await self._server.start()
            # Use the actual bound port if the caller requested port 0.
            self._announcer.server_port = self._server.listening_port
            await self._announcer.start()
            identity = await asyncio.wait_for(ready, self.timeout)
            await self._announcer.stop()  # Never redirect a connected collector.
            result = await asyncio.wait_for(discover_p17(
                self._send, collector_product_number=identity.product_number,
                configured_device_code=self.device_code, reported_device_code=identity.reported_device_code,
                max_address=1, device_address=self.device_address), self.timeout)
            self._device = result.inverters[0]
            self.device_code = result.device_code
            self._protocol_id = str(self._device.metadata["PI"])
            self._slow.clear()
            self._slow_due = {"ET": 0.0, "ED": 0.0}
            self._energy_day = None
        except BaseException:
            await self.close()
            raise

    async def close(self) -> None:
        """Close the listener and collector connection."""
        announcer, server = self._announcer, self._server
        self._announcer = self._server = self._device = None
        if announcer is not None:
            await announcer.stop()
        if server is not None:
            await server.stop()

    async def _send(self, payload: bytes, device_code: int, address: int) -> bytes:
        if self._server is None:
            raise ConnectionError("collector is not connected")
        return await self._server.send_command(payload, device_code=device_code, device_address=address)

    async def _query(self, command: str) -> dict[str, Any]:
        if self._server is None or not self._server.connected or self._device is None:
            raise ConnectionError("collector is not connected")
        return await query_p17(self._send, self.device_code, self.device_address, command,
                               protocol_id=self._protocol_id, collector_address=self._device.collector_address)

    async def read(self) -> dict[str, Any]:
        """Return a fresh status snapshot. Optional energy readings can be older.

        Missing or unsupported values are omitted. Energy query times are
        included so callers can judge their age separately from live values.
        """
        async with self._read_lock:
            values = await self._query("GS")
            observed_at = datetime.now(timezone.utc).isoformat()
            try:
                values.update(await self._query("MOD"))
            except (TimeoutError, ProtocolError) as exc:
                logger.debug("Optional mode query failed: %s", exc)
            today = date.today().isoformat()
            if self._energy_day != today:
                self._slow.pop("Energy Today", None)
                self._slow.pop("Energy Today Date", None)
                self._slow.pop("energy_today_updated_at", None)
                self._slow_due["ED"] = 0.0
                self._energy_day = today
            for key, command, ttl in (("ET", "ET", 240), ("ED", "ED" + today.replace("-", ""), 60)):
                now = time.monotonic()
                if now < self._slow_due[key]:
                    continue
                try:
                    result = await self._query(command)
                    # Do not attribute a response across midnight to the new day.
                    if key != "ED" or result.get("Energy Today Date") == date.today().isoformat():
                        self._slow.update(result)
                        self._slow["energy_today_updated_at" if key == "ED" else "energy_total_updated_at"] = datetime.now(timezone.utc).isoformat()
                    self._slow_due[key] = now + ttl
                except (CommandNotSupported, TimeoutError, ProtocolError) as exc:
                    logger.warning("Optional %s query unavailable (%s); retrying later", key, exc)
                    self._slow_due[key] = now + 300
            if self._energy_day != date.today().isoformat():
                self._slow.pop("Energy Today", None)
                self._slow.pop("Energy Today Date", None)
                self._slow.pop("energy_today_updated_at", None)
                self._slow_due["ED"] = 0.0
                self._energy_day = date.today().isoformat()
            result = {_FIELDS[k]: v for k, v in {**values, **self._slow}.items() if k in _FIELDS}
            for key in ("energy_today_updated_at", "energy_total_updated_at"):
                if key in self._slow:
                    result[key] = self._slow[key]
            return {"timestamp": observed_at, "values": result}


async def watch(*, host_ip: str, collector_ip: str, interval: float = 20.0,
                retry_delay: float = 10.0, **client_options: Any) -> AsyncIterator[dict[str, Any]]:
    """Continuously yield readings, reconnecting after transport failures."""
    if interval < 5 or retry_delay <= 0:
        raise ValueError("interval must be at least 5 seconds and retry_delay must be positive")
    while True:
        try:
            async with EybondClient(host_ip=host_ip, collector_ip=collector_ip, **client_options) as client:
                while True:
                    started = time.monotonic()
                    yield await client.read()
                    await asyncio.sleep(max(0.1, interval - (time.monotonic() - started)))
        except (ConnectionError, TimeoutError, OSError, ProtocolError) as exc:
            logger.warning("Inverter connection unavailable (%s); retrying", exc)
            await asyncio.sleep(retry_delay)
