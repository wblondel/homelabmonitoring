"""Prometheus exporter for TP-Link PG2400P powerline adapters.

Each adapter is read on its own schedule, signing in and out every time because it only
accepts one session. The results are served over mutual TLS, to Prometheus only.
Standard library only.
"""

import signal
import ssl
import threading
import time
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from adapter import Adapter, AdapterError, Rejected

CONFIG = "/app/config.toml"
PASSWORD = "/run/secrets/powerline_password"
PORT = 9104
CLIENT_NAME = "prometheus"  # the only certificate allowed to read the metrics

METRICS = {
    "plc_up": ("gauge", "Whether the last reading of the adapter succeeded."),
    "plc_password_rejected": ("gauge", "The adapter refused the password; not retried."),
    "plc_poll_failures_total": ("counter", "Readings that failed, by reason."),
    "plc_poll_duration_seconds": ("gauge", "How long the last reading took."),
    "plc_last_success_timestamp_seconds": ("gauge", "When the adapter was last read."),
    "plc_info": ("gauge", "Adapter identity."),
    "plc_ethernet_port_speed_bits_per_second": ("gauge", "Socket link speed, 0 if unused."),
    "plc_ethernet_port_full_duplex": ("gauge", "Whether a linked socket is full duplex."),
    "plc_link_rate_bits_per_second": ("gauge", "Physical powerline rate with a peer."),
    "plc_link_attenuation_db": ("gauge", "Signal attenuation from a peer."),
    "plc_link_wire_length_meters": ("gauge", "Estimated cable length to a peer."),
    "plc_estimated_throughput_bits_per_second": ("gauge", "Adapter's usable rate estimate."),
    "plc_ghn_bytes_total": ("counter", "Bytes over the powerline."),
    "plc_ghn_packets_total": ("counter", "Packets over the powerline."),
    "plc_ghn_packet_errors_total": ("counter", "Packet errors on the powerline side."),
    "plc_ghn_packets_discarded_total": ("counter", "Packets discarded on the powerline side."),
    "plc_ghn_blocks_total": ("counter", "Powerline transmission blocks."),
    "plc_ghn_blocks_retransmitted_total": ("counter", "Blocks that had to be sent again."),
    "plc_ghn_blocks_received_errored_total": ("counter", "Blocks received damaged."),
    "plc_llc_errors_total": ("counter", "Frames failing the checksum or integrity check."),
    "plc_channel_adaptations_total": ("counter", "Link renegotiation events."),
    "plc_domain_master_losses_total": ("counter", "Times the network coordinator was lost."),
    "plc_ethernet_bytes_total": ("counter", "Bytes on the internal Ethernet interfaces."),
    "plc_ethernet_errors_total": ("counter", "Errors on the internal Ethernet interfaces."),
    "plc_ethernet_queue_full_total": ("counter", "Ethernet output queue overflows."),
}

# Names the adapter gives its counters -> metric and labels
G9962 = {
    "Bytes_TX": ("plc_ghn_bytes_total", {"direction": "tx"}),
    "Bytes_RX": ("plc_ghn_bytes_total", {"direction": "rx"}),
    "PKTS_TX": ("plc_ghn_packets_total", {"direction": "tx"}),
    "PKTS_RX": ("plc_ghn_packets_total", {"direction": "rx"}),
    "Errors_TX": ("plc_ghn_packet_errors_total", {"direction": "tx"}),
    "Errors_RX": ("plc_ghn_packet_errors_total", {"direction": "rx"}),
    "DISCARD_PKTS_TX": ("plc_ghn_packets_discarded_total", {"direction": "tx"}),
    "DISCARD_PKTS_RX": ("plc_ghn_packets_discarded_total", {"direction": "rx"}),
    "BLOCKS_TX": ("plc_ghn_blocks_total", {"direction": "tx"}),
    "BLOCKS_RX": ("plc_ghn_blocks_total", {"direction": "rx"}),
    "BLOCKS_RTX": ("plc_ghn_blocks_retransmitted_total", {}),
    "BLOCKS_ERROR_RX": ("plc_ghn_blocks_received_errored_total", {}),
}
LLC = {
    "LLC_CRC_ERRORS": ("plc_llc_errors_total", {"type": "crc"}),
    "LLC_CIPHER_MIC_ERRORS": ("plc_llc_errors_total", {"type": "mic"}),
}
CHANNEL = {
    name: ("plc_channel_adaptations_total", {"event": event})
    for name, event in {
        "First Time": "first_time",
        "BLER Incr": "errors_increased",
        "SNR decr": "noise_worse",
        "SNR Incr": "noise_better",
        "Adapt End KO": "failed",
        "Adapt End OK": "succeeded",
    }.items()
}
ETHERNET = {
    f"ETH{letter} {name}": (metric, {"interface": letter.lower()} | labels)
    for letter in "AB"
    for name, metric, labels in (
        ("Tx bytes", "plc_ethernet_bytes_total", {"direction": "tx"}),
        ("Rx bytes", "plc_ethernet_bytes_total", {"direction": "rx"}),
        ("Tx errors", "plc_ethernet_errors_total", {"direction": "tx"}),
        ("Rx errors", "plc_ethernet_errors_total", {"direction": "rx"}),
        ("Out Queue Full", "plc_ethernet_queue_full_total", {}),
    )
}
COUNTER_GROUPS = (
    ("QOS.STATS.G9962", "QOS.STATS.G9962_DESC", G9962),
    ("QOS.STATS.RX_LLC_ERRORS", "QOS.STATS.RX_LLC_ERRORS_DESC", LLC),
    ("QOS.STATS.CHANNEL_INFO", "QOS.STATS.CHANNEL_INFO_DESC", CHANNEL),
    ("ETHIFDRIVER.STATS.INFO", "ETHIFDRIVER.STATS.INFO_DESC", ETHERNET),
)
# "lan link speed" codes: (bits per second, full duplex)
PORT_SPEEDS = {
    0: (0, None),
    1: (10_000_000, False),
    2: (10_000_000, True),
    3: (100_000_000, False),
    4: (100_000_000, True),
    5: (1_000_000_000, False),
    6: (1_000_000_000, True),
}
NO_PEER = "00:00:00:00:00:00"


def collect(adapter, names):
    """Read one adapter inside an open session. `names` caches the counter descriptions."""
    samples = []

    identity = adapter.read(
        "SYSTEM.GENERAL.FW_VERSION",
        "SYSTEM.PRODUCTION.HW_PRODUCT",
        "SYSTEM.PRODUCTION.HW_REVISION",
    )
    node = adapter.read("SYSTEM.PRODUCTION.MAC_ADDR", "NODE.GENERAL.DEVICE_NAME")
    mac = node["SYSTEM.PRODUCTION.MAC_ADDR"].lower()
    firmware = identity["SYSTEM.GENERAL.FW_VERSION"]
    samples.append(
        (
            "plc_info",
            {
                "device_name": node["NODE.GENERAL.DEVICE_NAME"],
                "model": identity["SYSTEM.PRODUCTION.HW_PRODUCT"],
                "hardware": identity["SYSTEM.PRODUCTION.HW_REVISION"],
                "firmware": firmware,
                "mac": mac,
            },
            1,
        )
    )

    # One list per key, indexed alike: entry n of each is about the same adapter.
    links = adapter.read("DIDMNG.GENERAL.MACS", "DIDMNG.GENERAL.RX_BPS", "DIDMNG.GENERAL.TX_BPS")
    rx = links["DIDMNG.GENERAL.RX_BPS"].split(",")
    tx = links["DIDMNG.GENERAL.TX_BPS"].split(",")
    key = "DIDMNG.GENERAL.AVG_ATTENUATION"
    attenuation = adapter.read(key)[key].split(",")
    key = "DIDMNG.GENERAL.WIRE_LENGTH"
    length = adapter.read(key)[key].split(",")
    for index, peer in enumerate(links["DIDMNG.GENERAL.MACS"].lower().split(",")):
        if peer in (NO_PEER, mac):
            continue
        # The web page shows these values divided by 32 as Mbit/s.
        for direction, values in (("rx", rx), ("tx", tx)):
            rate = int(values[index]) // 32 * 1_000_000
            samples.append(
                ("plc_link_rate_bits_per_second", {"peer": peer, "direction": direction}, rate)
            )
        # Tenths of a dB; 0 or 2000 mean not measured yet.
        if 0 < int(attenuation[index]) < 2000:
            value = int(attenuation[index]) / 10
            samples.append(("plc_link_attenuation_db", {"peer": peer}, value))
        if int(length[index]) > 0:
            samples.append(("plc_link_wire_length_meters", {"peer": peer}, int(length[index])))

    key = "FLOWMONITOR.INFO.XPUT_INDICATOR"
    throughput = int(adapter.read(key)[key]) * 1_000_000
    samples.append(("plc_estimated_throughput_bits_per_second", {}, throughput))

    for values_key, names_key, wanted in COUNTER_GROUPS:
        if (firmware, names_key) not in names:
            text = adapter.read(names_key)[names_key]
            names[firmware, names_key] = [name.strip() for name in text.split(",")]
        values = adapter.read(values_key)[values_key].split(",")
        for name, value in zip(names[firmware, names_key], values):
            if name in wanted:
                metric, labels = wanted[name]
                samples.append((metric, labels, int(value)))

    key = "MASTERSELECTION.STATS.INFO"  # timer, milliseconds, losses
    losses = int(adapter.read(key)[key].split(",")[2])
    samples.append(("plc_domain_master_losses_total", {}, losses))

    speeds = adapter.link_speeds()
    for port in ("1", "2"):
        speed, full_duplex = PORT_SPEEDS[int(speeds[f"PORT{port}"])]
        samples.append(("plc_ethernet_port_speed_bits_per_second", {"port": port}, speed))
        if full_duplex is not None:
            samples.append(("plc_ethernet_port_full_duplex", {"port": port}, int(full_duplex)))
    return samples


class Poller(threading.Thread):
    def __init__(self, name, address, password, interval, stop):
        super().__init__(name=name, daemon=True)
        self.adapter = Adapter(address, password)
        self.interval = interval
        self.stop = stop
        self.names = {}
        self.lock = threading.Lock()
        self.samples = []
        self.failures = {"busy": 0, "unreachable": 0, "rejected": 0, "error": 0}
        self.up = 0
        self.rejected = False
        self.last_success = 0.0
        self.duration = 0.0
        self.state = None

    def log(self, state):
        # Only changes, so an adapter that stays unplugged does not fill the log.
        if state != self.state:
            print(f"{self.name}: {state}", flush=True)
            self.state = state

    def poll(self):
        started = time.monotonic()
        try:
            self.adapter.login()
            try:
                samples = collect(self.adapter, self.names)
            finally:
                try:
                    self.adapter.logout()
                except AdapterError:
                    pass  # the session then expires by itself
        except Exception as error:
            reason = getattr(error, "reason", "error")
            with self.lock:
                self.up = 0
                self.failures[reason] += 1
                self.rejected = isinstance(error, Rejected)
            self.log(f"{reason} ({type(error).__name__}: {error})")
        else:
            with self.lock:
                self.up = 1
                self.samples = samples
                self.last_success = time.time()
            self.log("ok")
        with self.lock:
            self.duration = time.monotonic() - started

    def run(self):
        while not self.stop.is_set():
            started = time.monotonic()
            self.poll()
            if self.rejected:
                # About ten wrong passwords lock the adapter: wait for a restart.
                print(f"{self.name}: not trying again until restarted", flush=True)
                return
            self.stop.wait(max(5.0, self.interval - (time.monotonic() - started)))

    def snapshot(self):
        with self.lock:
            samples = [
                ("plc_up", {}, self.up),
                ("plc_password_rejected", {}, int(self.rejected)),
                ("plc_poll_duration_seconds", {}, round(self.duration, 3)),
            ]
            samples += [
                ("plc_poll_failures_total", {"reason": reason}, count)
                for reason, count in self.failures.items()
            ]
            if self.last_success:
                samples.append(("plc_last_success_timestamp_seconds", {}, self.last_success))
            # Ride out one missed reading, but never present old values as current.
            if time.time() - self.last_success < 2.5 * self.interval:
                samples += self.samples
        return [(metric, {"adapter": self.name} | labels, value) for metric, labels, value in samples]


def escape(value):
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def render(samples):
    lines = []
    for metric, (kind, text) in METRICS.items():
        rows = [(labels, value) for name, labels, value in samples if name == metric]
        if not rows:
            continue
        lines += [f"# HELP {metric} {text}", f"# TYPE {metric} {kind}"]
        for labels, value in rows:
            inside = ",".join(f'{key}="{escape(item)}"' for key, item in labels.items())
            lines.append(f"{metric}{{{inside}}} {value}")
    return ("\n".join(lines) + "\n").encode()


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, pollers):
        self.pollers = pollers
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_3
        self.context.load_cert_chain("/certs/server.crt", "/certs/server.key")
        self.context.load_verify_locations("/certs/ca.crt")
        self.context.verify_mode = ssl.CERT_REQUIRED
        super().__init__(("0.0.0.0", PORT), Handler)

    def finish_request(self, request, client_address):
        # Handshake in the request's own thread, so a stalled client blocks nobody.
        request.settimeout(10)
        try:
            with self.context.wrap_socket(request, server_side=True) as connection:
                names = connection.getpeercert().get("subjectAltName", ())
                if ("DNS", CLIENT_NAME) in names:
                    super().finish_request(connection, client_address)
        except OSError:
            pass  # includes every TLS failure


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        body = render([s for poller in self.server.pollers for s in poller.snapshot()])
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main():
    with open(CONFIG, "rb") as file:
        config = tomllib.load(file)
    with open(PASSWORD, encoding="utf-8") as file:
        password = file.read().rstrip("\r\n")
    if not password:
        raise SystemExit(f"{PASSWORD} is empty")
    stop = threading.Event()
    pollers = [
        Poller(
            entry.get("name", entry["address"]),
            entry["address"],
            password,
            config["interval"],
            stop,
        )
        for entry in config["adapters"]
    ]
    server = Server(pollers)
    signal.signal(signal.SIGTERM, lambda *args: stop.set())
    signal.signal(signal.SIGINT, lambda *args: stop.set())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for poller in pollers:
        poller.start()
    stop.wait()
    # Let readings in progress finish, so that they sign out.
    for poller in pollers:
        poller.join()


if __name__ == "__main__":
    main()
