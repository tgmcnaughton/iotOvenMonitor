# Double oven InfluxDB collector

This standalone Python 3.10+ service subscribes to the same Particle product
`oven-data` event stream as the existing dashboard. No browser or firmware
change is required. The existing GitHub Pages dashboard is unchanged.

## Setup (InfluxDB OSS 2.x, Linux)

1. Create an InfluxDB bucket called `oven_monitor` (for example, with a 365-day
   retention period) and a token with write permission to that bucket only.
   Use a read-only token separately in Grafana. Never place an InfluxDB token
   in GitHub Pages or the repository.
2. Reuse the device/product IDs and an events:get-only Particle API user
   token from your working dashboard, preferably a separate restricted token
   for this collector. Keep credentials outside the repository.
3. From the repository root:

       install -d -m 700 ~/.config
       install -m 600 collector/oven-collector.env.example ~/.config/oven-collector.env
       nano ~/.config/oven-collector.env

   Fill in the actual values. The collector uses HTTP only for a local/trusted
   InfluxDB connection; use HTTPS if traffic crosses an untrusted network.
4. Test in the foreground (no external Python packages needed):

       set -a
       source ~/.config/oven-collector.env
       set +a
       cd collector
       python3 -m unittest -v
       OVEN_OUTBOX="$HOME/.local/state/oven-collector/outbox.sqlite3" python3 -u oven_collector.py

   Look for "Particle stream connected", "Queued ... temperature samples",
   and "InfluxDB acknowledged ... packets". With a cool stable oven the
   next event can take up to 120 seconds. Ctrl-C stops the foreground process.
5. Install the user service (adjust WorkingDirectory in the unit if your
   checkout is not at ~/Code-Aragorn/iotOvenMonitor):

       mkdir -p ~/.config/systemd/user
       cp oven-collector.service ~/.config/systemd/user/
       systemctl --user daemon-reload
       systemctl --user enable --now oven-collector.service
       journalctl --user -u oven-collector.service -f

   Run only one collector instance per device. To run even when logged out,
   enable user lingering if appropriate: `loginctl enable-linger "$USER"`.

## Schema

- `oven_temperature`: tags `device`, `oven` ("1" or "2"); fields
  `temperature_f` (float Fahrenheit, omitted for missing samples), `valid`
  (boolean), `session` and `sequence` (integers).
- `oven_status`: same tags; fields `mode` and `fault` (integers), recorded
  at the newest sample timestamp in the event. Mode 0 = cool/stable, 1 =
  warm/stable, 2 = changing. Fault 0 = OK; other codes indicate probe error.
- Timestamps use the device's absolute UTC epoch seconds minus each row's
  offset, not the time the collector received the event. Every batched row
  gets written, including invalid-sample metadata. Replayed identical points
  are idempotent by measurement + tag set + timestamp in InfluxDB.
- A persistent SQLite outbox saves received packets before the write worker
  sends them. InfluxDB failures leave packets in the outbox, with retry.
  This does not guarantee recovery for events missed while the Particle
  stream or collector is offline. The firmware's overlapping batch may
  recover recent samples; longer gaps are possible. Watch disk usage if
  InfluxDB is down for extended periods. The outbox is not automatically
  capped or pruned before acknowledgement.

## Grafana (Flux query)

Use an InfluxDB 2.x data source and a separate bucket-read token. For a time
series panel with both ovens, use:

```flux
from(bucket: "oven_monitor")
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "oven_temperature" and r._field == "temperature_f")
  |> aggregateWindow(every: v.windowPeriod, fn: mean, createEmpty: false)
```

For current temperature Stat panels, query the most recent reading per oven
without averaging:

```flux
from(bucket: "oven_monitor")
  |> range(start: -5m)
  |> filter(fn: (r) => r._measurement == "oven_temperature" and r._field == "temperature_f")
  |> last()
```

Check `valid` and `oven_status` separately and flag stale data; the latest
non-null temperature alone is not proof that a probe is functioning. Current
readings can be up to 120 seconds apart while idle. A kitchen display should
show last timestamp, fault status and a stale warning (e.g. when no packet
arrives for 270 seconds). Do not interpolate across extended gaps.

Suggested dashboard: two large Fahrenheit readouts and a two-series chart,
30-minute default range, 5-second refresh; kiosk mode on a phone. For an old
Kindle whose browser cannot run Grafana well, serve a small LAN-only webpage
or periodically generated image with a server-side read-only InfluxDB
connection. Do not expose InfluxDB directly to the public Internet.

## Status

Unit tests cover decoding, malformed samples, the device filter, SSE framing
and durable outbox retry. Live Particle and InfluxDB integration needs actual
credentials and network access to your server; it has not been tested here.
