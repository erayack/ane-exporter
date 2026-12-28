# ane-exporter

A native Prometheus exporter for the Apple Neural Engine on macOS. Reports ANE driver activity, system-wide power and energy, unified memory, and thermal pressure. No sudo or third-party runtime required.

## Run

Install Xcode Command Line Tools, then run:

```sh
make
.build/ane-exporter
```

[View metrics](http://127.0.0.1:9811/metrics) or use `.build/ane-exporter --once` for one sample. Defaults: `--port 9811 --interval-ms 1000`.

## Optional Grafana dashboard

Requires Docker Compose, tmux, and Python 3. Start this **instead of** the standalone exporter.

```sh
./stack.sh up
open http://127.0.0.1:3000
```

Stop with `./stack.sh down`. The stack publishes on localhost. Grafana allows anonymous viewing. Keep `.build/admin-password` private.

## Reading the metrics

- `apple_soc_power_watts{domain="ane"}` — estimated ANE power, not utilization.
- `rate(apple_ane_commands_total[10s])` — driver commands per second, not inferences.

Tested on M4 Pro with macOS 15.7. The exporter uses private IOReport APIs. Available counters vary by chip and OS.

IOReport references: [macmon](https://github.com/vladkens/macmon) and [swift-soc-metrics](https://github.com/GoodOlClint/swift-soc-metrics). See [notices](Notices/).
