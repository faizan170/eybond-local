"""Exercise UDP callback, TCP framing, discovery, CRC and normalized readings."""
import asyncio
from datetime import date
from types import SimpleNamespace

from eybond_local import EybondClient
from eybond_local._protocol.protocol import (
    FC_FORWARD_TO_DEVICE, FC_HEARTBEAT, HEADER_SIZE, crc16_xmodem,
    decode_header, encode_header,
)


def response(text):
    body = text.encode("ascii")
    content = b"^D" + f"{len(body) + 3:03d}".encode("ascii") + body
    return content + crc16_xmodem(content).to_bytes(2, "big") + b"\r"


def test_client_with_simulated_logger(monkeypatch):
    import eybond_local.client as module

    # Production rejects loopback as a collector address. This isolated test
    # uses only loopback and substitutes that one user-input check.
    monkeypatch.setattr(module, "ipaddress", SimpleNamespace(
        ip_address=lambda value: SimpleNamespace(is_loopback=False)
    ))
    commands = []

    async def exercise():
        tasks = set()

        async def fake_inverter(host, port):
            reader, writer = await asyncio.open_connection(host, port)
            try:
                while True:
                    header = decode_header(await reader.readexactly(HEADER_SIZE))
                    payload = await reader.readexactly(header.payload_length)
                    if header.function_code == FC_HEARTBEAT:
                        answer = b"FAKE-COLLECTOR"
                    elif header.function_code == FC_FORWARD_TO_DEVICE:
                        command = payload[5:-3].decode("ascii")
                        commands.append(command)
                        if command == "PI":
                            answer = response("18")
                        elif command == "ID":
                            answer = response("04TEST")
                        elif command == "VFW":
                            answer = response("06925,08110,00000")
                        elif command == "PIRI":
                            answer = response("2300,100,2300,500,100,5000,6000,480")
                        elif command == "GS":
                            fields = ["0"] * 28
                            for index, value in {0: "2300", 1: "500", 2: "2300", 3: "500",
                                                 4: "500", 5: "450", 6: "8", 7: "500",
                                                 12: "75", 16: "1200", 18: "3200"}.items():
                                fields[index] = value
                            answer = response(",".join(fields))
                        elif command == "MOD":
                            answer = response("03")
                        elif command == "ET":
                            answer = response("12345678")
                        elif command.startswith("ED"):
                            answer = response("12500")
                        else:
                            raise AssertionError(f"unexpected command: {command}")
                    else:
                        raise AssertionError(f"unexpected function: {header.function_code}")
                    writer.write(encode_header(header.transaction_id, header.device_code,
                                               HEADER_SIZE + len(answer), header.device_address,
                                               header.function_code) + answer)
                    await writer.drain()
            except asyncio.IncompleteReadError:
                pass
            finally:
                writer.close()
                await writer.wait_closed()

        class Collector(asyncio.DatagramProtocol):
            def __init__(self):
                self.connected = False

            def datagram_received(self, data, addr):
                if self.connected:
                    return
                target = data.decode("ascii").removeprefix("set>server=").split(";")[0]
                host, port = target.rsplit(":", 1)
                self.connected = True
                task = asyncio.create_task(fake_inverter(host, int(port)))
                tasks.add(task)
                task.add_done_callback(tasks.discard)

        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(Collector, local_addr=("127.0.0.1", 0))
        udp_port = transport.get_extra_info("sockname")[1]
        try:
            async with EybondClient(host_ip="127.0.0.1", collector_ip="127.0.0.1",
                                    port=0, udp_port=udp_port, timeout=5) as client:
                reading = await asyncio.wait_for(client.read(), timeout=5)
                assert reading["values"]["grid_voltage_v"] == 230
                assert reading["values"]["pv1_power_w"] == 1200
                assert reading["values"]["energy_total_kwh"] == 12345.678
                assert reading["values"]["energy_today_wh"] == 12500
                assert reading["values"]["energy_today_date"] == date.today().isoformat()
        finally:
            transport.close()
            if tasks:
                await asyncio.gather(*tasks)

    asyncio.run(exercise())
    assert all(cmd in commands for cmd in ("PI", "GS", "MOD", "ET"))
    assert any(cmd.startswith("ED") for cmd in commands)
