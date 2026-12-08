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

The two unsecured links are limits of the devices; see [Security](#security).

## Setup

1. In SwOS, open the **SNMP** tab, tick **Enabled** and note the **Community**.
2. Give each device a fixed IP (static, or a DHCP reservation). Each address goes in two
   places: where it is read, and the firewall line in [`compose.yaml`](compose.yaml) that
   allows it.

   | Device             | Read from                                                              | Firewall        |
   | ------------------ | ---------------------------------------------------------------------- | --------------- |
   | Switch             | [`prometheus/targets/switches.yml`](prometheus/targets/switches.yml)   | `snmp-net`      |
   | Freebox            | `address` in [`freebox/config.toml`](freebox/config.toml)              | `freebox-net`   |
   | Powerline adapters | [`powerline/config.toml`](powerline/config.toml)                       | `powerline-net` |

3. Create the secrets. It asks for the SNMP community and for the web password of the
   powerline adapters (the same on both; read [Security](#security) before choosing it),
   and generates the rest.

   ```sh
   ./scripts/init-secrets.sh
   ```

   To change the Grafana user name or how long data is kept, `cp .env.example .env` and
   edit it.

4. Create the certificates:

   ```sh
   ./scripts/gen-certs.sh
   ```

5. Register with the Freebox, and accept "Prometheus Exporter" on its screen. The first
   run builds the images, which takes a few minutes.

   ```sh
   docker compose run --rm freebox-exporter -c /etc/freebox-exporter/config.toml register
   ```

   Then, in Freebox OS under Settings → Access management → Applications, **turn off every
   permission** of the app. The Freebox grants several by default, access to your files
   and contacts among them, and monitoring needs none.

6. Start, give it a minute, then check:

   ```sh
   docker compose up -d
   ./scripts/check.sh
   ```

7. Tell macOS to trust the browser certificate authority (it asks for your password):

   ```sh
   security add-trusted-cert -r trustRoot -p ssl -k ~/Library/Keychains/login.keychain-db certs/ca.crt
   ```

   Firefox keeps its own list: import `certs/ca.crt` under
   Settings → Certificates → Authorities.

The dashboards are at **https://localhost:3000**. The user is `admin` and the password is
in `secrets/grafana_admin_password`. Do not click through a certificate warning: once
step 7 is done, a warning means something is wrong.

| Dashboard          | What it is                                                         |
| ------------------ | ------------------------------------------------------------------ |
| CRS305 switch      | The home page                                                      |
| Freebox Ultra      | Everyday view of the Freebox                                       |
| Freebox detailed   | The exporter's own board: per-station Wi-Fi, packets, DHCP, VPN, … |
| Powerline adapters | Link rate, damaged blocks, attenuation and traffic of the adapters |

The links at the top of each one lead to the others.

Grafana only reads the password file when its database is first created. To change the
password later:

```sh
rm secrets/grafana_admin_password && ./scripts/init-secrets.sh
docker compose exec -T grafana grafana cli admin reset-admin-password --password-from-stdin < secrets/grafana_admin_password
```

## Security

| Connection                      | Protection                                      |
| ------------------------------- | ----------------------------------------------- |
| Browser → Grafana               | TLS 1.3, listening on this Mac only, password   |
| Grafana → Prometheus            | TLS 1.3, both sides verified by certificate     |
| Prometheus → snmp_exporter      | TLS 1.3, both sides verified by certificate     |
| Prometheus → Freebox proxy      | TLS 1.3, both sides verified by certificate     |
| Prometheus → powerline-exporter | TLS 1.3, both sides verified by certificate     |
| freebox-exporter → Freebox      | TLS, verified against Free's own root CAs only  |
| snmp_exporter → switch          | **None.** SwOS only offers SNMP v1/v2c          |
| powerline-exporter → adapters   | **None.** The adapters only offer plain HTTP    |

**If one of the programs is broken into**, this is what holds it in:

- **A firewall around everything that can see your network.** Each exporter, and Grafana,
  runs behind its own ([`netguard/`](netguard/)). An exporter can open connections to its
  own device on one port and nothing else: not your other devices, not this Mac, not the
  internet, not even a DNS lookup of an outside name. Grafana can only query Prometheus.
  Prometheus is on internal Docker networks, with no way out.
- **Containers with nothing to spare.** Read-only filesystems, no Linux capabilities,
  unprivileged users, memory and process limits, and no shell. The exceptions are the four
  firewall containers, which have a shell and run as root with `NET_ADMIN` to load their
  rules, and listen on nothing.
- **Each secret in its own file**, given only to the service that needs it, and not shown
  by `docker inspect`. The same goes for private keys.
- **Grafana does not talk to the internet.** Its plugins are installed when the image is
  built and none can be added from the web page. No sign-up, no basic auth, no public or
  external snapshots, and a Content-Security-Policy for the browser.
- **Prometheus rejects oversized replies**, so forged readings cannot fill the disk.

Also: images are pinned by digest, so a tag cannot be swapped underneath you.
`scripts/gen-certs.sh` deletes each CA key after signing, and the CA you trust signs only
Grafana's certificate and is restricted to `localhost`. If you commit changes, turn on
the hook that refuses to commit a secret: `git config core.hooksPath .githooks`.

### Checking

```sh
./scripts/check.sh          # containers, firewalls, secrets, mutual TLS, Freebox rights
./scripts/check.sh --scan   # and known vulnerabilities that have a fix
```

### What this cannot protect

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

**This Mac.** Whoever can use your account, or Docker, can read the secrets and control
the stack. Keep FileVault and the macOS firewall on, and lock the screen. The stored
metrics include device names, MAC addresses and your public IP.

**The Freebox token** is kept in the `freebox-data` volume. Revoke it under Settings →
Access management → Applications. You can also refuse new application requests once
registered, and turn off remote access if you do not manage the box from outside.

**Flaws not yet fixed upstream.** A scan finds one in a library built into Grafana
(`openfga`, an authorisation engine); only a new Grafana release removes it.

### Changing the Grafana secret key

This makes what Grafana already stored unreadable, so reset its database too. The
dashboards and data source come back from this folder, and metrics are kept by
Prometheus. Anything you made inside Grafana is lost.

```sh
rm secrets/grafana_secret_key && ./scripts/init-secrets.sh
docker compose rm -sf grafana
docker volume rm homelabmonitoring_grafana-data
docker compose up -d
```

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

[`.github/dependabot.yml`](.github/dependabot.yml) has GitHub propose newer images. By
hand, change a tag and its digest, which this prints:

```sh
docker buildx imagetools inspect prom/prometheus:vX.Y.Z-distroless --format '{{.Manifest.Digest}}'
```

Then, as after merging one of its pull requests, rebuild, restart and check. Compose does
not rebuild by itself. `--no-cache` also picks up newer Alpine packages for the firewall
image.

```sh
docker compose build --no-cache
docker compose up -d
./scripts/check.sh --scan
```

| Image                    | Pinned in                                          | Releases                                                          |
| ------------------------ | -------------------------------------------------- | ----------------------------------------------------------------- |
| Prometheus               | `compose.yaml`                                     | [releases](https://github.com/prometheus/prometheus/releases)     |
| snmp_exporter            | `compose.yaml`                                     | [releases](https://github.com/prometheus/snmp_exporter/releases)  |
| Python (powerline)       | `compose.yaml`                                     | [releases](https://www.python.org/downloads/)                     |
| Grafana and its plugins  | [`grafana/Dockerfile`](grafana/Dockerfile)         | [releases](https://github.com/grafana/grafana/releases)           |
| ghostunnel               | [`ghostunnel/Dockerfile`](ghostunnel/Dockerfile)   | [releases](https://github.com/ghostunnel/ghostunnel/releases)     |
| Freebox exporter         | [`freebox/Dockerfile`](freebox/Dockerfile)         | [releases](https://github.com/shackerd/freebox-exporter-rs/releases) |
| Firewall (Alpine)        | [`netguard/Dockerfile`](netguard/Dockerfile)       | [releases](https://alpinelinux.org/releases/)                     |

**Built here:** Grafana (the official image without a shell or bundled plugins, plus the
four used here), ghostunnel (current Go toolchain, TLS 1.3 only), the Freebox exporter and
the firewall.
Plugin versions, source commits and the Rust crates patched in `freebox/Dockerfile` are
not tracked by Dependabot. When moving to a newer release, drop the patches it includes.

**The powerline exporter** is the code in [`powerline/`](powerline/), run by Chainguard's
Python image with no extra packages. Only its `latest` tag is free, so a new digest can
bring a new Python version. After changing the code or the image, run its tests:

```sh
docker run --rm --network none -v "$PWD/powerline:/app:ro" \
  "$(docker compose config --images | grep chainguard/python)" -B -m unittest discover -s /app
```

**The Freebox exporter is built here** from a pinned commit, because the published
arm64 image of 0.0.29 crashes on most starts. [`freebox/Dockerfile`](freebox/Dockerfile)
lists the changes.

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
- **Changed the community or the powerline password?** Delete `secrets/snmp_auth.yml` or
  `secrets/powerline_password`, run `./scripts/init-secrets.sh`, then
  `docker compose up -d --force-recreate snmp-exporter` (or `powerline-exporter`).
- **Changed a device address, or added one?** Update both places listed in setup step 2,
  then run `docker compose up -d`. An address missing from the firewall is unreachable.
- **Powerline web pages:** an adapter accepts one session at a time. It is read for about
  10 seconds every minute; while you are signed in, its graphs pause.
- **Another SwOS switch** (same community): add its IP to `switches.yml`, and
  `"--device", "udp:<ip>:161"` to `snmp-net`. It shows up in the dashboard's **Switch**
  menu. The panels assume five ports.
- **Editing a dashboard:** the provisioned ones are read-only. Save a copy in Grafana,
  or export its JSON over the file in `grafana/dashboards/`.
- **Access from other devices:** add the Mac's hostname to both `nameConstraints` and
  the `grafana` line in `scripts/gen-certs.sh`, run it with `--force`, set
  `GF_SERVER_ROOT_URL` and `GF_SERVER_DOMAIN`, and publish `3000:3000` instead of
  `127.0.0.1:3000:3000` on `grafana-net`. Each device must also trust `certs/ca.crt`.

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
  Check the community, the IP (in both places), and SwOS **System → Allow From**.
- **Freebox shows "No data":** `docker compose logs freebox-exporter`. If the token was
  revoked, register again (setup step 5).
- **Powerline "Not read":** `docker compose logs powerline-exporter`. `busy` means
  someone is signed in to the adapter. `rejected` means a wrong password: the exporter
  stops there, since about ten wrong tries lock the adapter. Fix the password as under
  [Day to day](#day-to-day).
- **One source stops after a firewall container restarted on its own:** its service is
  left with no network, on purpose. `docker compose up -d --force-recreate` fixes it.
- **No data at all:** `docker compose logs prometheus grafana`. An `x509` error means
  the certificates do not match what is running; recreate the containers.
- **Blue ⓘ on some panels:** Prometheus notes that some counter names lack a `_total`
  suffix. It is harmless.
