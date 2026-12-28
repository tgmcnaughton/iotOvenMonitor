# iotOvenMonitor

This is the consolidated double-oven monitor project.

```text
iotOvenMonitor/
├── collector/
├── oven-kiosk/
├── firmware/
│   └── particle/
├── web/
├── github-pages/
└── tests/
```

## Latest adaptive-cooldown update

Replacement files only; copy over the matching paths in your existing project.
This patch is based on the saved Dec 25 firmware and Dec 28 collector/kiosk,
including the chart overlay. Back up any newer local modifications first.

## New schedule (shared by both probes)

| State | Physical sample | Retain and publish |
|---|---:|---:|
| Both below 100°F, neither reheating | 1 s | 30 min |
| Both below 200°F, cooling, neither reheating | 1 s | 5 min |
| Changing outside slow states or reheating | 1 s | 1 s retained / 5 s published |
| Warm/stable outside slow states | 1 s | 10 s retained / 30 s published |
| Cool/stable outside slow states | 1 s | 60 s retained / 120 s published |

Both probes must be valid and below the threshold. The cooldown mode persists
during pauses in cooling until reheating or a threshold/mode change. A 1°F rise
from the low-water mark, a fault transition or an upward threshold crossing
exits slow mode. The fast hold is at least 15 seconds from the last detected
rise/fault. Mode transitions send a fresh packet subject to the existing
5-second minimum publish attempt spacing. No sensor sleep is used.

## Install in this order

1. Replace collector/oven_collector.py on aragorn. Restart the collector
   first: systemctl --user restart oven-collector.service
   (If running in a terminal instead, restart that process.)
2. Replace oven-kiosk/app.py and oven-kiosk/static/app.js. Preserve your other
   static files, .env, tokens, and virtual environment. Restart:
   systemctl --user restart oven-kiosk.service
   Refresh the browser. The backend fetches latest values even when no sample
   falls within the selected chart period; the graph uses stored sequence
   and session numbers to distinguish sparse samples from missing records.
3. If using GitHub Pages, replace the repository's root index.html with
   github-pages/docs/index.html. Keep the current config.json and .nojekyll
   unchanged. If using the standalone web app, replace web/index.html.
   These dashboards accept modes 0 through 4.
4. Replace firmware/particle/OvenTelemetry.h (firmware/particle/firmware.ino is
   provided unchanged for convenience). Recompile for the original Photon using the existing
   Particle Device OS and Adafruit_MAX31856 dependency, then flash as usual.
   Do not flash until the collector and your dashboards are updated.

The wire format remains v1; mode 3 = cooling, mode 4 = idle. Existing mode
values 0-2 are unchanged. The updated collector and viewers accept old
firmware too. Old collectors reject new modes, hence the installation order.

## Verification
Host-side C++ telemetry tests, standalone and GitHub Pages JS tests,
collector unit tests, and kiosk backend/demo tests passed with the
existing kiosk static assets. No live Particle flash, hardware test,
InfluxDB integration test, or deployment to aragorn/GitHub performed.
