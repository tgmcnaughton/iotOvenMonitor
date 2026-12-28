#!/usr/bin/env python3
"""Particle oven-data SSE -> durable SQLite outbox -> InfluxDB OSS v2."""
import json
import logging
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

LOG = logging.getLogger("oven-collector")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


HTTP = build_opener(NoRedirect())


def integer(x):
    return type(x) is int


def decode(envelope, device):
    """Return line protocol preserving sample times and tenths of a degree."""
    event = json.loads(envelope)
    if str(event.get("coreid", "")).lower() != device:
        return []
    p = json.loads(event["data"])
    if p.get("v") != 1 or not isinstance(p.get("d"), list):
        raise ValueError("unsupported telemetry format")
    rows = p["d"]
    if not rows:
        return []
    t, s, q, m, f = (p[k] for k in ("t", "s", "q", "m", "f"))
    if not (all(integer(x) for x in (t, s, q, m)) and
            0 < t <= 9223372036 and s > 0 and q >= len(rows) and
            0 <= m <= 4 and len(rows) <= 20 and isinstance(f, list) and
            len(f) == 2 and all(integer(x) and 0 <= x <= 256 for x in f)):
        raise ValueError("invalid telemetry header")
    result = []
    prev = 0
    for i, r in enumerate(rows):
        if not (isinstance(r, list) and len(r) == 3 and
                integer(r[0]) and r[0] >= 0 and
                all(x is None or (integer(x) and -4000 <= x <= 25000)
                    for x in r[1:])):
            raise ValueError("invalid sample")
        ts = t - r[0]
        if ts <= prev:
            raise ValueError("invalid sample order")
        prev = ts
        for j, value in enumerate(r[1:]):
            fields = f"valid={str(value is not None).lower()},session={s}i,sequence={q-len(rows)+1+i}i"
            if value is not None:
                fields += f",temperature_f={value / 10:.1f}"
            result.append(f"oven_temperature,device={device},oven={j+1} {fields} {ts}")
    if prev != t:
        raise ValueError("missing latest sample")
    # Fault and mode describe the latest row only, not all historical rows.
    for j, fault in enumerate(f):
        result.append(f"oven_status,device={device},oven={j+1} fault={fault}i,mode={m}i {t}")
    return result


def sse_events(stream):
    name, data = "", []
    while True:
        line = stream.readline(65537)
        if not line:
            return
        if len(line) > 65536:
            raise ValueError("oversized SSE line")
        line = line.decode("utf-8").rstrip("\r\n")
        if not line:
            if name == "oven-data" and data:
                yield "\n".join(data)
            name, data = "", []
        elif line.startswith("event:"):
            name = line[6:].lstrip(" ")
        elif line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
            if sum(map(len, data)) > 65536:
                raise ValueError("oversized SSE event")


def db_open(path):
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
    db.commit()
    return db


def enqueue(db, lines):
    if lines:
        with db:
            db.execute("INSERT INTO outbox(body) VALUES (?)", ("\n".join(lines),))


def flush(db, write):
    rows = db.execute("SELECT id, body FROM outbox ORDER BY id LIMIT 100").fetchall()
    if not rows:
        return 0
    write("\n".join(body for _, body in rows))
    with db:
        db.executemany("DELETE FROM outbox WHERE id=?", [(i,) for i, _ in rows])
    return len(rows)


def make_writer(url, org, bucket, token):
    endpoint = url.rstrip("/") + "/api/v2/write?" + urlencode(
        {"org": org, "bucket": bucket, "precision": "s"})
    def write(body):
        request = Request(endpoint, body.encode(), method="POST", headers={
            "Authorization": "Token " + token,
            "Content-Type": "text/plain; charset=utf-8",
            "Accept": "application/json"})
        with HTTP.open(request, timeout=15) as response:
            if not 200 <= response.status < 300:
                raise RuntimeError("write not acknowledged")
    return write


def writer_loop(path, write, stop):
    db = db_open(path)
    delay = 1
    try:
        while not stop.is_set():
            try:
                n = flush(db, write)
                delay = 1
                if n:
                    LOG.info("InfluxDB acknowledged %d packets", n)
                else:
                    stop.wait(1)
            except Exception as exc:
                LOG.warning("InfluxDB write failed (%s%s); retaining queued packets; retry in %ds",
                            type(exc).__name__, f" HTTP {exc.code}" if isinstance(exc, HTTPError) else "", delay)
                stop.wait(delay)
                delay = min(delay * 2, 60)
    finally:
        db.close()


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Missing environment variable: {name}")
    return value


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    product = required("PARTICLE_PRODUCT_ID")
    device = required("PARTICLE_DEVICE_ID").lower()
    particle_token = required("PARTICLE_TOKEN")
    url = required("INFLUX_URL")
    org, bucket, token = (required(k) for k in ("INFLUX_ORG", "INFLUX_BUCKET", "INFLUX_TOKEN"))
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", product) or not re.fullmatch(r"[a-f0-9]{24}", device):
        raise SystemExit("Invalid Particle product/device ID")
    if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
        raise SystemExit("Invalid InfluxDB URL")
    path = Path(os.environ.get("OVEN_OUTBOX", "oven-outbox.sqlite3")).expanduser()
    os.umask(0o077)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = db_open(path)
    stop = threading.Event()
    writer = threading.Thread(target=writer_loop, args=(path, make_writer(url, org, bucket, token), stop), daemon=True)
    writer.start()
    endpoint = f"https://api.particle.io/v1/products/{quote(product, safe='')}/events/oven-data"
    delay = 1
    try:
        while True:
            try:
                request = Request(endpoint, headers={"Authorization": "Bearer " + particle_token,
                                                      "Accept": "text/event-stream"})
                with HTTP.open(request, timeout=1900) as response:
                    LOG.info("Particle stream connected")
                    for event in sse_events(response):
                        try:
                            lines = decode(event, device)
                        except (ValueError, KeyError, TypeError, AttributeError) as exc:
                            LOG.warning("Skipped malformed telemetry (%s)", type(exc).__name__)
                            continue
                        if lines:
                            enqueue(db, lines)
                            LOG.info("Queued %d temperature samples", (len(lines) - 2) // 2)
                            delay = 1
                LOG.warning("Particle stream closed")
            except (OSError, ValueError) as exc:
                LOG.warning("Particle stream interrupted (%s%s)", type(exc).__name__,
                            f" HTTP {exc.code}" if isinstance(exc, HTTPError) else "")
            time.sleep(delay)
            delay = min(delay * 2, 60)
    except KeyboardInterrupt:
        LOG.info("Stopping; unacknowledged packets remain in outbox")
    finally:
        stop.set()
        writer.join(timeout=20)
        db.close()


if __name__ == "__main__":
    main()
