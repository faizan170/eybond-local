"""Usage: python examples/http_api.py HOST_IP COLLECTOR_IP (requires Flask)."""
import asyncio
import sys
import threading
import time

from flask import Flask, jsonify
from eybond_local import watch

app = Flask(__name__)
lock = threading.Lock()
state = {"reading": None, "received": None}
INTERVAL = 20


async def collect(host_ip, collector_ip):
    async for reading in watch(host_ip=host_ip, collector_ip=collector_ip, interval=INTERVAL):
        with lock:
            state.update(reading=reading, received=time.monotonic())


@app.get("/readings")
def readings():
    with lock:
        reading, received = state["reading"], state["received"]
    if received is None or time.monotonic() - received > INTERVAL * 3:
        return jsonify(error="No recent reading"), 503
    return jsonify(**reading, age_seconds=round(time.monotonic() - received, 1))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    threading.Thread(target=lambda: asyncio.run(collect(*sys.argv[1:])), daemon=True).start()
    # localhost only; the reloader must stay off to avoid two collector clients.
    app.run(host="127.0.0.1", port=8080, use_reloader=False)
