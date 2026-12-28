"""Local dual-oven kitchen display. Tokens stay on the server."""
import csv
import io
import json
import logging
import math
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

from fastapi import FastAPI, HTTPException, Request as WebRequest
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger("oven-kiosk")
RANGES = (15, 30, 60, 120)
STALE_SECONDS = 270
STALE_BY_MODE = {3: 615, 4: 3615}
OVENS = ("1", "2")

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

HTTP = build_opener(NoRedirect())

def epoch(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()

def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")

def csv_rows(raw):
    """Parse Influx annotated CSV, including repeated headers and multiple yields."""
    header = None
    for row in csv.reader(io.StringIO(raw)):
        if not row or row[0].startswith("#"):
            continue
        if "_time" in row and "_field" in row and "_value" in row:
            header = row
            continue
        if header is not None and len(row) == len(header):
            yield dict(zip(header, row))

class Influx:
    def __init__(self, env):
        self.url = env.get("INFLUX_URL", "http://127.0.0.1:8086").rstrip("/")
        self.org = env.get("INFLUX_ORG", "Cypress")
        self.bucket = env.get("INFLUX_BUCKET", "oven_monitor")
        self.device = env.get("PARTICLE_DEVICE_ID", "").lower()
        self.read_token = env.get("INFLUX_READ_TOKEN", "")
        self.write_token = env.get("INFLUX_SETPOINT_WRITE_TOKEN", "")
        if not re.fullmatch("[a-f0-9]{24}", self.device):
            raise ValueError("PARTICLE_DEVICE_ID must contain 24 hexadecimal characters")
        if not self.read_token or not self.write_token:
            raise ValueError("Both InfluxDB read and setpoint write tokens are required")
        if urlsplit(self.url).scheme not in ("http", "https") or not urlsplit(self.url).hostname:
            raise ValueError("INFLUX_URL must be an HTTP(S) URL")

    def query(self, query):
        req = Request(self.url + "/api/v2/query?" + urlencode({"org": self.org}),
                      data=query.encode(), method="POST",
                      headers={"Authorization": "Token " + self.read_token,
                               "Accept": "application/csv", "Content-Type": "application/vnd.flux",
                               "Accept-Encoding": "identity"})
        with HTTP.open(req, timeout=12) as res:
            return list(csv_rows(res.read().decode("utf-8")))

    def dashboard(self, minutes, now):
        start = now - minutes * 60
        bucket = json.dumps(self.bucket)
        device = json.dumps(self.device)
        # Separate yields retain original field types; merging is performed in Python.
        base = f'from(bucket: {bucket})'
        filt = f'|> filter(fn: (r) => r.device == {device} and (r.oven == "1" or r.oven == "2"))'
        query = f'''
{base} |> range(start: time(v: "{iso(start)}"), stop: time(v: "{iso(now)}"))
  {filt}
  |> filter(fn: (r) => r._measurement == "oven_temperature" and (r._field == "temperature_f" or r._field == "valid" or r._field == "session" or r._field == "sequence"))
  |> yield(name: "samples")
{base} |> range(start: -24h, stop: time(v: "{iso(now)}"))
  {filt}
  |> filter(fn: (r) => r._measurement == "oven_temperature" and (r._field == "temperature_f" or r._field == "valid"))
  |> last() |> yield(name: "latest")
{base} |> range(start: -24h, stop: time(v: "{iso(now)}"))
  {filt}
  |> filter(fn: (r) => r._measurement == "oven_status" and (r._field == "fault" or r._field == "mode"))
  |> last() |> yield(name: "fault")
{base} |> range(start: 0, stop: time(v: "{iso(start)}"))
  {filt}
  |> filter(fn: (r) => r._measurement == "oven_setpoint" and r._field == "setpoint_f")
  |> last() |> yield(name: "before")
{base} |> range(start: time(v: "{iso(start)}"), stop: time(v: "{iso(now)}"))
  {filt}
  |> filter(fn: (r) => r._measurement == "oven_setpoint" and r._field == "setpoint_f")
  |> yield(name: "targets")
'''
        return summarize(self.query(query), start, now)

    def setpoint(self, oven, target, now):
        body = f"oven_setpoint,device={self.device},oven={oven} setpoint_f={target:.1f} {int(now * 1000)}"
        req = Request(self.url + "/api/v2/write?" + urlencode({"org": self.org, "bucket": self.bucket, "precision": "ms"}),
                      data=body.encode(), method="POST",
                      headers={"Authorization": "Token " + self.write_token,
                               "Content-Type": "text/plain; charset=utf-8"})
        with HTTP.open(req, timeout=12) as res:
            if not 200 <= res.status < 300:
                raise RuntimeError("Setpoint write not acknowledged")

def summarize(rows, start, now):
    sample = {o: {} for o in OVENS}
    targets = {o: {} for o in OVENS}
    faults = {}
    modes = {}
    for r in rows:
        o = r.get("oven")
        if o not in OVENS:
            continue
        try:
            t = epoch(r["_time"])
            field, value = r["_field"], r["_value"]
            if field == "temperature_f":
                v = float(value)
                if math.isfinite(v):
                    sample[o].setdefault(t, {})["temp"] = v
            elif field == "valid":
                sample[o].setdefault(t, {})["valid"] = value.lower() == "true"
            elif field in ("session", "sequence"):
                sample[o].setdefault(t, {})[field] = int(value)
            elif field == "mode":
                if o not in modes or t >= modes[o][0]:
                    modes[o] = (t, int(value))
            elif field == "fault":
                if o not in faults or t >= faults[o][0]:
                    faults[o] = (t, int(value))
            elif field == "setpoint_f":
                v = float(value)
                if math.isfinite(v) and 0 <= v <= 600:
                    targets[o][t] = v
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
    result = []
    for o in OVENS:
        ordered = sorted((t,d) for t,d in sample[o].items() if "valid" in d)
        series = [[t, d.get("temp") if d.get("valid") else None] for t,d in ordered if t >= start]
        gaps = []
        prev = None
        for t,d in ordered:
            if t < start: continue
            if prev:
                pt,pd = prev
                if all(k in d and k in pd for k in ("session","sequence")):
                    gap = d["session"] != pd["session"] or d["sequence"] != pd["sequence"] + 1
                else:
                    gap = t-pt > STALE_SECONDS
                if gap: gaps.append(t)
            prev = (t,d)
        changes = [[t,v] for t,v in sorted(targets[o].items())]
        latest = [ordered[-1][0], ordered[-1][1].get("temp") if ordered[-1][1].get("valid") else None] if ordered else None
        mode = modes.get(o)
        stale_seconds = STALE_BY_MODE.get(mode[1], STALE_SECONDS) if mode and latest and mode[0] >= latest[0] else STALE_SECONDS
        fault = faults.get(o)
        # Fault belongs to a particular packet, not necessarily every older sample.
        fault_active = bool(fault and fault[1] and (not latest or fault[0] >= latest[0]))
        age = max(0, now-latest[0]) if latest else None
        status = ("fault" if fault_active else "no_data" if not latest else
                  "stale" if age > stale_seconds else
                  "fault" if latest[1] is None else "live")
        result.append({"oven":o,"series":series,"targets":changes,
                       "target":changes[-1][1] if changes else 0,
                       "latest":latest,"age_seconds":age,"status":status,"stale_seconds":stale_seconds,"gaps":gaps,
                       "fault":fault[1] if fault_active else (256 if latest and latest[1] is None else 0)})
    return {"start":start,"now":now,"ovens":result,"demo":False}

class Demo:
    def __init__(self):
        self.lock = threading.Lock()
        t = time.time() - 7200
        self.changes = {"1":[[t,350.0]],"2":[[t,425.0]]}
    def dashboard(self, minutes, now):
        start = now - minutes * 60
        with self.lock:
            changes = {k:[list(p) for p in v] for k,v in self.changes.items()}
        result=[]
        for o in OVENS:
            def val(t):
                return round((354 if o=="1" else 423) + (12 if o=="1" else 9)
                             * math.sin(t/60 * 2*math.pi/(10.6 if o=="1" else 13.4)),1)
            series=[[t,val(t)] for t in range(int(start),int(now)+1,15)]
            series.append([now,val(now)])
            result.append({"oven":o,"series":series,"targets":changes[o],
                           "target":changes[o][-1][1],"latest":series[-1],"status":"live",
                           "age_seconds":0,"fault":0})
        return {"start":start,"now":now,"ovens":result,"demo":True}
    def setpoint(self,oven,target,now):
        with self.lock:
            self.changes[oven].append([now,target])

class Setpoint(BaseModel):
    oven: str
    target_f: float = Field(ge=0,le=600,allow_inf_nan=False)

def create_app(backend=None):
    app = FastAPI(title="Oven monitor",docs_url=None,redoc_url=None,openapi_url=None)
    if backend is None:
        backend = Demo() if os.getenv("OVEN_DEMO","").lower() in ("1","true","yes") else Influx(os.environ)
    app.mount("/static",StaticFiles(directory=ROOT/"static"),name="static")
    @app.get("/")
    def index():
        return FileResponse(ROOT/"static"/"index.html",headers={"Cache-Control":"no-store"})
    @app.get("/api/dashboard")
    def dashboard(minutes: int=30):
        if minutes not in RANGES:
            raise HTTPException(400,"Choose 15, 30, 60 or 120 minutes")
        try:
            return JSONResponse(backend.dashboard(minutes,time.time()),headers={"Cache-Control":"no-store"})
        except Exception as exc:
            # Never reveal a credential, raw API body or query to the browser.
            LOG.warning("InfluxDB read failed: %s",type(exc).__name__)
            raise HTTPException(503,"Database unavailable; retrying")
    @app.post("/api/setpoint")
    def setpoint(data: Setpoint, request: WebRequest):
        # Only same-origin JSON requests are accepted from browsers; no CORS.
        origin=request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            raise HTTPException(403,"Cross-origin writes are not allowed")
        if request.headers.get("content-type","").split(";")[0].strip() != "application/json":
            raise HTTPException(415,"Use application/json")
        if data.oven not in OVENS or (data.target_f != 0 and data.target_f < 100):
            raise HTTPException(400,"Choose oven 1 or 2; temperature 100–600°F, or 0 for off")
        target=round(data.target_f,1)
        try:
            backend.setpoint(data.oven,target,time.time())
        except Exception as exc:
            LOG.warning("InfluxDB setpoint write failed: %s",type(exc).__name__)
            raise HTTPException(503,"Setpoint was not confirmed; retry")
        return {"oven":data.oven,"target_f":target}
    return app

# Uvicorn factory: uvicorn app:create_app --factory
