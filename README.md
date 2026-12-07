<img src="assets/icon.svg" width="64" height="64" alt="">

# HomelabMonitoring

Monitoring for a MikroTik CRS305-1G-4S+ running SwOS.

```
CRS305 ◀──SNMP v2c── snmp_exporter ◀──mTLS── Prometheus ◀──mTLS── Grafana ◀──HTTPS── browser
       (not secured)
```

## Setup

1. In SwOS, open the **SNMP** tab, tick **Enabled** and note the **Community**.
2. Give the switch a fixed IP (static, or a DHCP reservation) and put it in
   [`prometheus/targets/switches.yml`](prometheus/targets/switches.yml).
3. Create your settings file and fill it in:

   ```sh
   cp .env.example .env
   ```

4. Create the certificates, then start:

   ```sh
   ./scripts/gen-certs.sh
   docker compose up -d
   ```

5. Tell macOS to trust the certificate authority (it asks for your password):

   ```sh
   security add-trusted-cert -r trustRoot -p ssl -k ~/Library/Keychains/login.keychain-db certs/ca.crt
   ```

   Firefox keeps its own list: import `certs/ca.crt` under
   Settings → Certificates → Authorities.

The dashboard is at **https://localhost:3000**. Log in with `GRAFANA_ADMIN_USER` and
`GRAFANA_ADMIN_PASSWORD` from `.env`. Do not click through a certificate warning:
once step 5 is done, a warning means something is wrong.

Grafana only reads the password from `.env` when its data volume is first created.
To change it later:

```sh
docker compose exec grafana grafana cli admin reset-admin-password 'new-password'
```

## Security

| Connection                 | Protection                                           |
| -------------------------- | ---------------------------------------------------- |
| Browser → Grafana          | TLS 1.3, listening on this Mac only, password        |
| Grafana → Prometheus       | TLS 1.3, both sides verified by certificate          |
| Prometheus → snmp_exporter | TLS 1.3, both sides verified by certificate          |
| snmp_exporter → switch     | **None.** SwOS only offers SNMP v1/v2c               |

- Prometheus and the exporter publish no ports, and sit on internal Docker networks.
- `scripts/gen-certs.sh` deletes the CA key after signing, and the CA is restricted
  to the names used here, so trusting it does not let anyone impersonate other sites.
- Images are pinned by digest, so a tag cannot be swapped underneath you.

**The SNMP leg.** The community string and the statistics cross the network in clear
text, with nothing to prove who answered. Someone on your LAN who spoofs ARP could
read them or feed the dashboard false values. They cannot change the switch: SwOS
does not allow configuration over SNMP. The SwOS web page is also plain HTTP.

No setting in this project can fix that. The ways to do it are on the switch:

- A management VLAN carried only by the port this Mac is plugged into, so no other
  device shares that network segment. A mistake can lock you out of the switch.
- Booting the CRS305 into RouterOS and using SNMPv3 with authentication and
  encryption. This means configuring the switch again.

## Certificates

They expire after 824 days (the current ones on 10 March 2029). To renew:

```sh
./scripts/gen-certs.sh --force
docker compose up -d --force-recreate
```

Then repeat setup step 5 and delete the old "HomelabMonitoring local CA" in
Keychain Access.

## Updating

Versions are pinned in `compose.yaml`. To move one, change its tag and digest:

```sh
docker buildx imagetools inspect prom/prometheus:vX.Y.Z --format '{{.Manifest.Digest}}'
docker compose up -d
```

Release notes: [Prometheus](https://github.com/prometheus/prometheus/releases),
[snmp_exporter](https://github.com/prometheus/snmp_exporter/releases),
[Grafana](https://github.com/grafana/grafana/releases).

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
- **Access from other devices:** add the Mac's hostname to both `nameConstraints` and
  the `grafana` line in `scripts/gen-certs.sh`, renew the certificates, set
  `GF_SERVER_ROOT_URL`, and publish `3000:3000` instead of `127.0.0.1:3000:3000`.
  Each device must also trust `certs/ca.crt`.

## What SwOS does and does not report

Reported: per-port traffic, packets, errors, discards, link state and speed, uptime,
SwOS version, and CPU temperature.

Not reported: CPU or memory load.

SFP+ diagnostics (module temperature, optical power) return placeholder values for
the modules currently installed, which is usual for DAC cables and modules without
DDM. There is no dashboard panel for them.

## Troubleshooting

- **"Unreachable"** on the dashboard: `docker compose logs snmp-exporter` shows SNMP
  errors. Check the community, the IP, and SwOS **System → Allow From**.
- **No data at all:** `docker compose logs prometheus grafana`. An `x509` error means
  the certificates do not match what is running; recreate the containers.
- **Blue ⓘ on some panels:** Prometheus notes that SNMP counter names lack a
  `_total` suffix. It is harmless.
