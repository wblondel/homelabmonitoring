<img src="assets/icon.svg" width="64" height="64" alt="">

# HomelabMonitoring

Monitoring for a MikroTik CRS305-1G-4S+ running SwOS, a Freebox Ultra, and two TP-Link
PG2400P powerline adapters.

```
CRS305  ◀─SNMP v2c── snmp_exporter      ◀─mTLS─┐
        (not secured)                           │
Freebox ◀──HTTPS──── freebox-exporter   ◀─mTLS─┼─ Prometheus ◀─mTLS─ Grafana ◀─HTTPS─ browser
                                                │
PG2400P ◀──HTTP───── powerline-exporter ◀─mTLS─┘
        (not secured)
```

## Setup

1. In SwOS, open the **SNMP** tab, tick **Enabled** and note the **Community**.
2. Give the switch a fixed IP (static, or a DHCP reservation) and put it in
   [`prometheus/targets/switches.yml`](prometheus/targets/switches.yml).
   The Freebox address is `address` in [`freebox/config.toml`](freebox/config.toml).
   Give the powerline adapters fixed IPs too, listed in
   [`powerline/config.toml`](powerline/config.toml).
3. Create your settings file and fill it in. `openssl rand -hex 32` makes a value
   for `GRAFANA_SECRET_KEY`. `POWERLINE_PASSWORD` is the web password of the powerline
   adapters, the same on both; read [Security](#security) before choosing it.

   ```sh
   cp .env.example .env
   ```

4. Create the certificates:

   ```sh
   ./scripts/gen-certs.sh
   ```

5. Register with the Freebox, and accept "Prometheus Exporter" on its screen. The
   first run also builds the exporter, which takes a few minutes.

   ```sh
   docker compose run --rm freebox-exporter -c /etc/freebox-exporter/config.toml register
   ```

   Then, in Freebox OS under Settings → Access management → Applications, turn off
   any permissions the app was given. It only needs to read.

6. Start:

   ```sh
   docker compose up -d
   ```

7. Tell macOS to trust the browser certificate authority (it asks for your password):

   ```sh
   security add-trusted-cert -r trustRoot -p ssl -k ~/Library/Keychains/login.keychain-db certs/ca.crt
   ```

   Firefox keeps its own list: import `certs/ca.crt` under
   Settings → Certificates → Authorities.

The dashboards are at **https://localhost:3000**. Log in with `GRAFANA_ADMIN_USER` and
`GRAFANA_ADMIN_PASSWORD` from `.env`. Do not click through a certificate warning: once
step 7 is done, a warning means something is wrong.

| Dashboard          | What it is                                                         |
| ------------------ | ------------------------------------------------------------------ |
| CRS305 switch      | The home page                                                      |
| Freebox Ultra      | Everyday view of the Freebox                                       |
| Freebox detailed   | The exporter's own board: per-station Wi-Fi, packets, DHCP, VPN, … |
| Powerline adapters | Link rate, damaged blocks, attenuation and traffic of the adapters |

The links at the top of each one lead to the others.

Grafana only reads the password from `.env` when its data volume is first created.
To change it later:

```sh
docker compose exec grafana grafana cli admin reset-admin-password 'new-password'
```

## Security

| Connection                         | Protection                                         |
| ---------------------------------- | -------------------------------------------------- |
| Browser → Grafana                  | TLS 1.3, listening on this Mac only, password      |
| Grafana → Prometheus               | TLS 1.3, both sides verified by certificate        |
| Prometheus → snmp_exporter         | TLS 1.3, both sides verified by certificate        |
| Prometheus → Freebox proxy         | TLS 1.3, both sides verified by certificate        |
| Prometheus → powerline-exporter    | TLS 1.3, both sides verified by certificate        |
| freebox-exporter → Freebox         | TLS, verified against Free's own root CAs only     |
| snmp_exporter → switch             | **None.** SwOS only offers SNMP v1/v2c             |
| powerline-exporter → adapters      | **None.** The adapters only offer plain HTTP       |

- Only Grafana publishes a port. The links between containers are on internal Docker
  networks.
- `scripts/gen-certs.sh` deletes each CA key after signing. The CA you trust signs only
  Grafana's certificate and is restricted to `localhost`.
- Downloaded images are pinned by digest, so a tag cannot be swapped underneath you.
- Grafana encrypts the secrets it stores with `GRAFANA_SECRET_KEY`, not with the
  public key it ships with.

**Changing `GRAFANA_SECRET_KEY`** makes what Grafana already stored unreadable, so reset
its database too. The dashboards and data source come back from this folder, and metrics
are kept by Prometheus. Anything you made inside Grafana is lost.

```sh
docker compose rm -sf grafana
docker volume rm homelabmonitoring_grafana-data
docker compose up -d
```

**The Freebox token.** The exporter holds an app token, in the `freebox-data` volume.
Revoke it under Settings → Access management → Applications. In Freebox OS you can also
refuse new application requests once registered, and turn off remote API access if you
do not manage the box from outside.

**The SNMP leg.** The community string and the statistics cross the network in clear
text, with nothing to prove who answered. Someone on your LAN who spoofs ARP could
read them or feed the dashboard false values. They cannot change the switch: SwOS
does not allow configuration over SNMP. The SwOS web page is also plain HTTP.

No setting in this project can fix that. The ways to do it are on the switch:

- A management VLAN carried only by the port this Mac is plugged into, so no other
  device shares that network segment. A mistake can lock you out of the switch.
- Booting the CRS305 into RouterOS and using SNMPv3 with authentication and
  encryption. This means configuring the switch again.

**The powerline leg is the weakest.** The adapters have no HTTPS, so each reading sends
a hash of their password, then a session token, in clear text. The hash alone is enough
to sign in. Someone on your LAN who intercepts it could change settings, reset the
adapters or upload firmware to them, and could feed the dashboard false values. This
project only reads, but it cannot protect that connection.

- Give the adapters a password you use nowhere else.
- If that risk is not worth the graphs, run `docker compose stop powerline-exporter`
  (a later `docker compose up -d` starts it again).

## Certificates

There are two private authorities: `certs/ca.crt` for the browser, which you trust on
your Mac, and `certs/internal-ca.crt` for the containers. Certificates expire after 824
days. To see when:

```sh
openssl x509 -noout -enddate -in certs/grafana.crt
openssl x509 -noout -enddate -in certs/prometheus.crt
```

To renew the container certificates:

```sh
./scripts/gen-certs.sh --internal
docker compose up -d --force-recreate
```

To renew everything, use `--force` instead. Then repeat setup step 7 and delete the
old "HomelabMonitoring local CA" in Keychain Access.

## Updating

Versions are pinned in `compose.yaml`. To move one, change its tag and digest:

```sh
docker buildx imagetools inspect prom/prometheus:vX.Y.Z --format '{{.Manifest.Digest}}'
docker compose up -d
```

Release notes: [Prometheus](https://github.com/prometheus/prometheus/releases),
[snmp_exporter](https://github.com/prometheus/snmp_exporter/releases),
[Grafana](https://github.com/grafana/grafana/releases),
[ghostunnel](https://github.com/ghostunnel/ghostunnel/releases),
[freebox-exporter-rs](https://github.com/shackerd/freebox-exporter-rs/releases),
[Python](https://www.python.org/downloads/).

**The powerline exporter** is the code in [`powerline/`](powerline/), run by the official
Python image with no extra packages. After changing the code or the image, run its tests
with the image from `compose.yaml`:

```sh
docker run --rm --network none -v "$PWD/powerline:/app:ro" \
  "$(docker compose config --images | grep ^python)" python -B -m unittest discover -s /app
```

**The Freebox exporter is built here** from a pinned commit, because the published
arm64 image of 0.0.29 crashes on most starts. [`freebox/Dockerfile`](freebox/Dockerfile)
lists the two changes. To update it, change the commit there and the tag in
`compose.yaml`, then run `docker compose up -d --build`.

**The detailed Freebox dashboard** is a copy of `grafana-board.json` from
freebox-exporter-rs 0.0.29 ([MIT licence](grafana/dashboards/freebox-detailed.LICENSE)).
Changes: the News panel is gone (it loaded a feed through a third-party proxy), as are
the DDNS, xDSL, NAS, Download, VM and RAID parts; "Connections" only charts devices
seen in the selected time range; a few panels are taller. Redo these when updating it.

## Day to day

- **Stop / start:** `docker compose down` / `docker compose up -d`. Data is kept.
  `docker compose down -v` deletes it, including the Freebox token.
- **Gaps in graphs:** nothing is recorded while the Mac is asleep or Docker is not
  running. Enable "start at login" in OrbStack to survive reboots.
- **Changed the community or the powerline password?** Edit `.env`, then run
  `docker compose up -d`.
- **Powerline web pages:** an adapter accepts one session at a time. It is read for about
  10 seconds every minute; while you are signed in, its graphs pause.
- **Another SwOS switch** (same community): add its IP to `switches.yml`. It shows up
  in the dashboard's **Switch** menu. The panels assume five ports.
- **Editing a dashboard:** the provisioned ones are read-only. Save a copy in Grafana,
  or export its JSON over the file in `grafana/dashboards/`.
- **Access from other devices:** add the Mac's hostname to both `nameConstraints` and
  the `grafana` line in `scripts/gen-certs.sh`, run it with `--force`, set
  `GF_SERVER_ROOT_URL`, and publish `3000:3000` instead of `127.0.0.1:3000:3000`.
  Each device must also trust `certs/ca.crt`.

## What is and is not reported

**Switch:** per-port traffic, packets, errors, discards, link state and speed, uptime,
SwOS version, and CPU temperature. Not CPU or memory load. SFP+ module diagnostics
return placeholder values for the modules installed, as is usual for DAC cables.

**Freebox:** internet throughput and totals, fibre optical power, temperatures, fan
speed, LAN ports, Wi-Fi radios and clients, devices on the network, DHCP leases and
VPN servers. Device names, addresses and your public IP are stored in Prometheus for
the retention period. Collection is chosen under `[metrics]` in `freebox/config.toml`;
after a change, run `docker compose restart freebox-exporter`.

**Powerline adapters:** link rate in both directions, attenuation, estimated cable
length, the adapter's throughput estimate, powerline blocks (total, damaged, re-sent),
bytes, packets, drops and errors, renegotiations, coordinator losses and Ethernet socket
speeds. Which adapters to read, and how often, is in `powerline/config.toml`; after a
change, run `docker compose restart powerline-exporter`. The protocol was worked out by
[tp-link-pg2400p-reverse-engineering](https://github.com/MikeeI/tp-link-pg2400p-reverse-engineering)
and the Home Assistant integrations
[ha-currentlink](https://github.com/petrouv/ha-currentlink) and
[ha-tplink-powerline](https://github.com/crivabene/ha-tplink-powerline). Tested with
firmware 1.1.0.

## Troubleshooting

- **Switch "Unreachable":** `docker compose logs snmp-exporter` shows SNMP errors.
  Check the community, the IP, and SwOS **System → Allow From**.
- **Freebox shows "No data":** `docker compose logs freebox-exporter`. If the token was
  revoked, register again (setup step 5).
- **Powerline "Not read":** `docker compose logs powerline-exporter`. `busy` means
  someone is signed in to the adapter. `rejected` means a wrong password: the exporter
  stops there, since about ten wrong tries lock the adapter. Fix `.env`, then run
  `docker compose up -d --force-recreate powerline-exporter`.
- **No data at all:** `docker compose logs prometheus grafana`. An `x509` error means
  the certificates do not match what is running; recreate the containers.
- **Blue ⓘ on some panels:** Prometheus notes that some counter names lack a `_total`
  suffix. It is harmless.
