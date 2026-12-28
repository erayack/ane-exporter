# ane-exporter

A native Prometheus exporter for the Apple Neural Engine on macOS. Reports ANE driver activity, system-wide power and energy, unified memory, and thermal pressure. No sudo or third-party runtime required.

![Grafana overview of ANE driver activity, system power, thermal pressure and unified memory](monitoring/overview.png)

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

Ports bind to localhost. Local users can view Grafana and query metrics without signing in. Use `./stack.sh up --with-lab` to also collect and store ANE Lab metrics.

`./stack.sh down` keeps both volumes. Prometheus retention targets: 7 days or 512 MB, whichever comes first. Keep `.build/admin-password` private (mode 600). It initializes the account once; change an existing password in Grafana.

`monitoring/post.py` saves benchmarks privately in `.build/staged/results.json`. Review the device name, run ID, timestamps and measurements before publishing to `.build/dashboards/`.

## Reading the metrics

- `apple_soc_power_watts{domain="ane"}` — estimated ANE power, not utilization.
- `rate(apple_ane_commands_total[10s])` — driver commands per second, not inferences.

Tested on M4 Pro with macOS 15.7. The exporter uses private IOReport APIs. Available counters vary by chip and OS.

IOReport references: [macmon](https://github.com/vladkens/macmon) and [swift-soc-metrics](https://github.com/GoodOlClint/swift-soc-metrics). See [notices](Notices/).
