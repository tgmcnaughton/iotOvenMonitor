# Ovens — LAN kitchen display

An original, responsive dual-oven monitor for the iotOvenMonitor project.
It uses the existing InfluxDB OSS 2.x Flux schema and never contacts Particle
directly. Grafana and the collector remain unchanged.

## Features

- Large Fahrenheit readouts, individual probe/stale warnings, and live
  actual-minus-target feedback.
- Local D3 chart with 15, 30, 60 and 120-minute windows, touch/hover inspection,
  and historical dashed target lines. Invalid temperatures and gaps over 270
  seconds break the actual trace.
- Reference targets: edit the number, use ±5°F, then press Set. Enter 0 for
  off. A target is a reference for display only, not a physical oven control.
  Supported target is 100–600°F or 0.
- Setpoints saved as timestamped InfluxDB events, shared between devices; the
  historical plot preserves previous targets. Values are scoped to the same
  Photon device and oven tags as the collector. Targets persist as long as
  their events remain in bucket retention.
- If the backend becomes unavailable, the most recent display is retained
  but clearly marked offline; a successful poll restores live status.
- Polls every five seconds. No browser-local history or public CDN.
- The first probe (oven=1) is labeled Upper and the second Lower. Swap the
  labels in static/index.html and app.js if your sensors are reversed.

## Quick demo on Aragorn

Extract the zip into ~/Code-Aragorn/iotOvenMonitor so that it creates
the oven-kiosk directory:

    cd ~/Code-Aragorn/iotOvenMonitor/oven-kiosk
    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    OVEN_DEMO=1 .venv/bin/uvicorn app:create_app --factory --host 0.0.0.0 --port 8095

Open http://127.0.0.1:8095 on Aragorn or http://192.168.4.49:8095 on the phone
(or the address of the appropriate LAN interface). Demo data are simulated
and cannot write to the real database. Demo setpoints are in memory only.

Stop the demo with Ctrl-C before starting live mode.

## Live configuration

Use the existing InfluxDB bucket oven_monitor and organization Cypress.
Create or reuse a bucket-specific read token (e.g. the Grafana read token).
Create a dedicated bucket-specific write token for the kitchen app if possible;
the existing collector write-only token also works. InfluxDB 2.x token permissions
are bucket-level, not measurement-level. The app's API only writes oven_setpoint.
Do not expose tokens in JavaScript, GitHub, logs, or browser storage.

    install -d -m 700 ~/.config
    install -m 600 oven-kiosk.env.example ~/.config/oven-kiosk.env
    nano ~/.config/oven-kiosk.env

Set PARTICLE_DEVICE_ID to the exact existing device ID from
~/.config/oven-collector.env (no Particle token needed).
Set INFLUX_READ_TOKEN and INFLUX_SETPOINT_WRITE_TOKEN.
Leave INFLUX_URL=http://127.0.0.1:8086 if running natively on Aragorn.
The Grafana container's Docker gateway is irrelevant to this native app.

Run in the foreground:

    set -a
    source ~/.config/oven-kiosk.env
    set +a
    unset OVEN_DEMO
    .venv/bin/uvicorn app:create_app --factory --host 0.0.0.0 --port 8095

Open the phone page. Confirm temperatures match Grafana, enter a reference
target, tap Set, reload the page or open a second phone, and confirm the
setpoint is retained. Grafana's existing textbox variables are independent;
the kitchen app uses persistent oven_setpoint records.

## Start automatically

After live testing, stop the foreground service (Ctrl-C) and install:

    mkdir -p ~/.config/systemd/user
    cp oven-kiosk.service ~/.config/systemd/user/
    systemctl --user daemon-reload
    systemctl --user enable --now oven-kiosk.service
    journalctl --user -u oven-kiosk.service -f

Unit assumes ~/Code-Aragorn/iotOvenMonitor/oven-kiosk/.venv.
If port 8095 is in use change it in the command and unit. To keep a user service
running after logout, enable lingering if desired.

### LAN access and browser requirements

This is a trusted-LAN application. It binds to all interfaces on port 8095
and has no user authentication; anyone who can reach it can read temperatures
and change reference setpoints. Do not port-forward it to the internet or
expose it on an untrusted network. Use local firewall rules if needed to
restrict it to your trusted LAN. No inbound firewall change is included.
The app does not send commands to the range or Photon.

Test landscape mode in Chrome on the phone. A very old Kindle browser may
not support the required JavaScript/CSS; a simpler static e-ink view can be
added later. D3 v5.9.2 and its bundled license are included to avoid internet
dependencies at display time.

## Verification

Install httpx for API tests, then run:

    .venv/bin/pip install httpx
    .venv/bin/python -m unittest -v

Tests cover parsing, stale and invalid probe states, demo read/write,
invalid targets, cross-origin writes, mocked InfluxDB query/write requests,
and failure reporting. Actual live InfluxDB integration and physical
phone rendering require the local setup and are not asserted as tested.

The setpoint measurement in InfluxDB:
`oven_setpoint,device=<existing_device_id>,oven=1 setpoint_f=350.0 <epoch_ms>`
