"""Usage: python examples/mqtt.py HOST_IP COLLECTOR_IP MQTT_HOST (requires paho-mqtt)."""
import asyncio
import json
import sys

import paho.mqtt.client as mqtt
from eybond_local import watch


async def main(host_ip, collector_ip, mqtt_host):
    # This assumes a locally trusted broker. Configure TLS and credentials
    # on the MQTT client when required by your own broker.
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.connect(mqtt_host, 1883, keepalive=60)
    client.loop_start()
    try:
        async for reading in watch(host_ip=host_ip, collector_ip=collector_ip, interval=20):
            client.publish("inverter/readings", json.dumps(reading), qos=1, retain=False)
    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    try:
        asyncio.run(main(*sys.argv[1:]))
    except KeyboardInterrupt:
        pass
