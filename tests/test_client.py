import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from eybond_local import EybondClient, watch
from eybond_local._protocol.profile import CommandNotSupported, parse_command_response
from eybond_local._protocol.protocol import ProtocolError, build_p17_poll


def test_daily_energy_frame_and_crc():
    # A known valid frame for 91 Wh. The parser must reject corrupted frames.
    frame = b"^D009000091\x0e\x73\r"
    assert parse_command_response("ED20261211", frame, protocol_id="18") == {
        "Energy Today": 91, "Energy Today Date": "2026-12-11"
    }
    assert build_p17_poll("ED20261211", escape_crc=False).startswith(b"^P013ED20261211")
    with pytest.raises(ProtocolError):
        parse_command_response("ED20261211", frame[:-3] + b"\x00\x00\r", protocol_id="18")


def test_connect_discover_and_close_without_hardware(monkeypatch):
    import eybond_local.client as module

    events = []

    class Server:
        def __init__(self, **kwargs):
            self.on_ready = kwargs["on_ready"]
            self.connected = True
            self.listening_port = 8899

        async def start(self):
            events.append("listen")
            await self.on_ready(SimpleNamespace(product_number="fixture", reported_device_code=258))

        async def stop(self):
            events.append("close")
            self.connected = False

    class Announcer:
        def __init__(self, **kwargs):
            self.server_port = kwargs["server_port"]

        async def start(self):
            events.append("announce")

        async def stop(self):
            events.append("stop-announcing")

    async def discover(send, **kwargs):
        events.append("discover")
        assert kwargs["configured_device_code"] == 2452
        assert kwargs["reported_device_code"] == 258
        assert kwargs["device_address"] == 1
        return SimpleNamespace(device_code=2452, inverters=[
            SimpleNamespace(metadata={"PI": "18"}, collector_address=1)
        ])

    monkeypatch.setattr(module, "CollectorServer", Server)
    monkeypatch.setattr(module, "CollectorAnnouncer", Announcer)
    monkeypatch.setattr(module, "discover_p17", discover)

    async def exercise():
        async with EybondClient(host_ip="192.168.1.10", collector_ip="192.168.1.50") as client:
            assert client._protocol_id == "18"
            assert events[:4] == ["listen", "announce", "stop-announcing", "discover"]
        assert events[-1] == "close"

    asyncio.run(exercise())


def test_read_maps_units_caches_energy_and_resets_at_midnight(monkeypatch):
    import eybond_local.client as module

    day = date(2026, 12, 11)
    requests = []
    reject_daily = False

    class Clock:
        @staticmethod
        def today():
            return day

    client = EybondClient(host_ip="192.168.1.10", collector_ip="192.168.1.50")

    async def query(command):
        requests.append(command)
        if command == "GS":
            return {"Grid Voltage": 230.5, "PV1 Charger Power": 800}
        if command == "MOD":
            return {"Operating mode": "Battery"}
        if command == "ET":
            return {"Energy Total": 1000.5}
        if command.startswith("ED"):
            if reject_daily:
                raise CommandNotSupported(command)
            return {"Energy Today": 2500, "Energy Today Date": day.isoformat()}
        raise AssertionError(command)

    monkeypatch.setattr(module, "date", Clock)
    monkeypatch.setattr(client, "_query", query)

    async def exercise():
        nonlocal day, reject_daily
        first = await client.read()
        assert first["values"]["grid_voltage_v"] == 230.5
        assert first["values"]["energy_today_wh"] == 2500
        assert first["values"]["energy_total_kwh"] == 1000.5
        assert first["values"]["energy_today_updated_at"]
        second = await client.read()
        assert second["values"]["energy_today_wh"] == 2500
        assert requests.count("ET") == 1
        assert requests.count("ED20261211") == 1
        day = date(2026, 12, 12)
        reject_daily = True
        tomorrow = await client.read()
        assert "energy_today_wh" not in tomorrow["values"]
        assert tomorrow["values"]["grid_voltage_v"] == 230.5
        assert "ED20261212" in requests

    asyncio.run(exercise())


def test_connection_failure_closes_listener(monkeypatch):
    import eybond_local.client as module
    events = []

    class Server:
        def __init__(self, **kwargs):
            self.listening_port = 8899

        async def start(self):
            pass

        async def stop(self):
            events.append("closed")

    class Announcer:
        def __init__(self, **kwargs):
            self.server_port = kwargs["server_port"]

        async def start(self):
            pass

        async def stop(self):
            pass

    monkeypatch.setattr(module, "CollectorServer", Server)
    monkeypatch.setattr(module, "CollectorAnnouncer", Announcer)

    async def exercise():
        client = EybondClient(host_ip="192.168.1.10", collector_ip="192.168.1.50", timeout=0.01)
        with pytest.raises(TimeoutError):
            await client.connect()
        assert events == ["closed"]
        assert client._server is None

    asyncio.run(exercise())


def test_watch_retries_and_closes(monkeypatch):
    import eybond_local.client as module
    attempts = []
    closed = []

    class FakeClient:
        def __init__(self, **kwargs):
            attempts.append(kwargs)

        async def __aenter__(self):
            if len(attempts) == 1:
                raise ConnectionError("temporary")
            return self

        async def __aexit__(self, *_):
            closed.append(True)

        async def read(self):
            return {"timestamp": "test", "values": {"grid_voltage_v": 230}}

    monkeypatch.setattr(module, "EybondClient", FakeClient)

    async def exercise():
        stream = watch(host_ip="192.168.1.10", collector_ip="192.168.1.50", retry_delay=0.001)
        assert (await anext(stream))["values"]["grid_voltage_v"] == 230
        await stream.aclose()
        assert len(attempts) == 2
        assert closed == [True]

    asyncio.run(exercise())


def test_rejects_non_lan_addresses_and_bad_intervals():
    with pytest.raises(ValueError):
        EybondClient(host_ip="127.0.0.1", collector_ip="192.168.1.50")
    with pytest.raises(ValueError):
        EybondClient(host_ip="192.168.1.10", collector_ip="8.8.8.8")
    async def exercise():
        with pytest.raises(ValueError):
            await anext(watch(host_ip="192.168.1.10", collector_ip="192.168.1.50", interval=1))
    asyncio.run(exercise())
