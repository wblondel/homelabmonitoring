<img src="assets/icon.svg" width="64" height="64" alt="">

# HomelabMonitoring

Monitoring for a MikroTik CRS305-1G-4S+ running SwOS, over SNMP v2c.

```
CRS305 ──SNMP──▶ snmp_exporter ◀── Prometheus ◀── Grafana
```

## Setup

1. In SwOS, open the **SNMP** tab, tick **Enabled** and note the **Community**.
2. Give the switch a fixed IP (static, or a DHCP reservation) and put it in
   [`prometheus/targets/switches.yml`](prometheus/targets/switches.yml).
3. Create your settings file and fill it in:

   ```sh
   cp .env.example .env
   ```

4. Start:

   ```sh
   docker compose up -d
   ```

| What       | Where                  | Login                                     |
| ---------- | ---------------------- | ----------------------------------------- |
| Dashboard  | http://localhost:3000  | `GRAFANA_ADMIN_USER` / `..._PASSWORD`     |
| Prometheus | http://localhost:9090  | none                                      |

Grafana only reads the password from `.env` when its data volume is first created.
To change it later:

```sh
docker compose exec grafana grafana cli admin reset-admin-password 'new-password'
```

## Day to day

- **Stop / start:** `docker compose down` / `docker compose up -d`. Data is kept.
  `docker compose down -v` deletes it.
- **Gaps in graphs:** nothing is recorded while the Mac is asleep or Docker is not
  running. Enable "start at login" in OrbStack to survive reboots.
- **Changed the community?** Edit `.env`, then run `docker compose up -d`.
- **Another SwOS switch** (same community): add its IP to `switches.yml`. It shows up
  in the dashboard's **Switch** menu. The panels assume five ports.
- **Editing the dashboard:** the provisioned one is read-only. Save a copy in Grafana,
  or export its JSON over `grafana/dashboards/crs305.json`.
- **Access from other devices:** in `compose.yaml`, change `127.0.0.1:3000:3000`
  to `3000:3000`. Leave Prometheus on localhost; it has no authentication.

## What SwOS does and does not report

Reported: per-port traffic, packets, errors, discards, link state and speed, uptime,
SwOS version, and CPU temperature.

Not reported: CPU or memory load.

SFP+ diagnostics (module temperature, optical power) return placeholder values for
the modules currently installed, which is usual for DAC cables and modules without
DDM. There is no dashboard panel for them.

## Troubleshooting

- **"Unreachable"** on the dashboard: http://localhost:9090/targets shows the error.
  Check the community, the IP, and SwOS **System → Allow From**.
- **Blue ⓘ on some panels:** Prometheus notes that SNMP counter names lack a
  `_total` suffix. It is harmless.
