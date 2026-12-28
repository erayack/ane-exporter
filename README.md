# ane-exporter

A read-only Prometheus exporter for the Apple Neural Engine on macOS. It collects system-wide power, energy, driver activity, unified memory and thermal pressure. Tested on an M4 Pro running macOS 15.7.

The native collector runs without sudo, Docker, Python or third-party libraries.

![Real CPU, GPU and ANE load test in Grafana](docs/grafana/overview.png)

[Driver counters](docs/grafana/driver.png) · [Energy](docs/grafana/energy.png) · [Optional ANE Lab integration](docs/grafana/inference.png)

## Just the collector

Install the Apple developer command-line tools, then run these commands from the repository root:

```sh
make
.build/ane-exporter --once
.build/ane-exporter --port 9811 --interval-ms 1000
# Another terminal:
curl -fsS http://127.0.0.1:9811/metrics
```

The foreground binary binds IPv4 loopback only. Ctrl-C stops it. Default 1 Hz, range 100–10,000 ms. Faster sampling adds overhead. No disk storage, outbound requests, process enumeration, shell commands or model execution. `make test` runs hardware smoke and HTTP tests with Python 3. Use a different port if running a second copy.

- `src/sampler.c` dynamically loads private libIOReport, subscribes to named scalar channels, and accumulates validated deltas. Mach host statistics + sysctl supply memory data.
- `src/http.c` uses nonblocking BSD sockets and poll, fixed buffers and a single monotonic deadline loop. A scrape reads the latest snapshot; it never triggers another hardware sample.
- `src/thermal.m` is the only Objective-C: a bridge to the supported NSProcessInfo thermal API. No temperature is inferred.
- Private channel names and symbols can vary across chips and OS updates. Startup fails if IOReport cannot be opened or subscribed. A missing channel is omitted, not reported as zero. Energy support is restricted to known top-level names and units. Do not equate any reading with a hardware occupancy percentage.

## Optional local Prometheus + Grafana

Requires Docker Compose (tested with OrbStack on macOS), tmux and Python 3 for dashboard generation. Ensure ports 9811, 9090 and 3000 are available. The hardware dashboards work without ANE Lab. The [inference and combined panels](docs/grafana/post.png) additionally require ANE Lab, which is not included in this repository. Use `./stack.sh up --with-lab` to start a neighboring `../ane-lab` checkout, or start it on 8377 yourself. The helper detects its read-only metrics endpoint each time you run `up`.

```sh
./stack.sh up
open http://127.0.0.1:3000/d/ane-overview/silicon-overview
# Stop the containers and managed processes; independently started Lab stays running:
./stack.sh down
```

Grafana and Prometheus publish on 127.0.0.1 only. Native sampling stays on the Mac; the container must be able to reach host loopback through host.docker.internal. Native processes started by the helper use a dedicated `tmux -L ane-monitoring` server. No login item or LaunchAgent is installed. Run down/up to restart the native binary after rebuilding. The existing session is left alone by repeat up commands.

- [Overview](http://127.0.0.1:3000/d/ane-overview/silicon-overview) · [Driver](http://127.0.0.1:3000/d/ane-driver/ane-driver) · [Energy](http://127.0.0.1:3000/d/ane-energy/energy) · [Optional inference](http://127.0.0.1:3000/d/ane-inference/inference)
- [Prometheus targets](http://127.0.0.1:9090/targets) · [Alert rules](http://127.0.0.1:9090/alerts). Alerts are local only; no external notifier is configured. Retention: 7 days or 512 MB of TSDB blocks, whichever is reached first; WAL/head can add space.
- Grafana anonymous access is Viewer only. Local users and containers with access to host loopback can read these metrics. Do not expose this stack publicly. Admin username: admin. Random initial password file: `.build/admin-password` (mode 0600). Keep it private, and preserve it with the Grafana volume; recreating the file does not reset an existing database password.
- Dashboard definitions are generated from `monitoring/dashboards.py`. Run `make dashboards` to refresh them. Do not share `.build/`, container data or credentials.

## Static comparison for sharing

[Example: M4 Pro eight-layer comparison](docs/grafana/results.png)

After a complete 8-layer **chain** run with all four engines, use `make dashboards`, then `python3 monitoring/post.py ../ane-lab/results/<run-id>.json`. Grafana provisions a separate dashboard at `/d/ane-results` using its built-in CSV reader with the actual measurements embedded. If updating an existing stack, restart only Grafana once to provision the CSV datasource. No simulated series or historical Prometheus writes. The original live dashboard remains at `/d/ane-post`.

The two ratios compare median direct ANE vs Metal GPU throughput and evaluations per joule respectively. Per-item energy covers the CPU, GPU, DRAM and ANE domains together. The chart uses measured per-second throughput windows, not driver events; the plotted times are approximate to the second. Blank slots indicate setup, warmup or incomplete windows. This is a fixed synthetic benchmark, not a model-independent speedup.

## Reading the numbers

`apple_soc_power_watts{domain="ane"}` is the latest energy delta divided by elapsed sample time. GPU, CPU and DRAM are separate domains. For sustained estimates use `rate(apple_soc_energy_joules_total[30s])`. Counters start at exporter launch; use rate/increase across restarts. These are system-wide Energy Model estimates, not wall power. Memory used approximates internal + wired + compressed pages.

`rate(apple_ane_commands_total[10s])` is a driver event rate, not inferences/s. Additional H11ANE counters cover responses, interrupts, power transitions, memory requests, buffer traffic, I/O and logs. A command and its response can occur in different windows. Empty joules/command panels are expected when idle. Thermal state: nominal 0, fair 1, serious 2, critical 3.

The optional ANE Lab endpoint exposes a busy flag plus cached medians by shape and backend for the latest complete four-engine full sweep. Relative error is the worst trial. No timestamps, paths or model identifiers are used as labels. These numbers are not a system-wide trace of individual inferences.

## Verification

```sh
make test
docker compose exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
curl -fsS http://127.0.0.1:9811/metrics | docker compose exec -T prometheus promtool check metrics
```

On this M4 Pro a 12-second direct-ANE test measured 59.872 J on the ANE domain inside the worker. The independently sampled exporter observed 59.899 J across the wider window including setup and warmups. This checks collection and unit conversion against a second reader of the same counters; it is not external power-meter validation.

IOReport ABI and channel references: [macmon](https://github.com/vladkens/macmon/tree/73d58f51f609cc7c4285440a76e931dfd20f3e11) and [swift-soc-metrics](https://github.com/GoodOlClint/swift-soc-metrics/tree/7454da9c72d420e602e54fa07aa23885de574961). See `Notices/`.
