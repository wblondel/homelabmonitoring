"""Checks the exporter against a stand-in adapter, so that failure cases never reach a real
one. Run it as described in the README."""

import hashlib
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

import adapter
import exporter

adapter.PACING = 0

OWN, PEER = "02:00:00:00:00:04", "02:00:00:00:00:05"
PASSWORD = "correct horse"
VALUES = {
    "SYSTEM.GENERAL.FW_VERSION": "1.1.0 Build 20250710 Rel.56841",
    "SYSTEM.PRODUCTION.HW_PRODUCT": "PG2400P",
    "SYSTEM.PRODUCTION.HW_REVISION": "1.0",
    "SYSTEM.PRODUCTION.MAC_ADDR": OWN,
    "NODE.GENERAL.DEVICE_NAME": 'Device_"0004"',
    "DIDMNG.GENERAL.MACS": f"00:00:00:00:00:00,{PEER},{OWN}",
    "DIDMNG.GENERAL.RX_BPS": "0,6423,0",
    "DIDMNG.GENERAL.TX_BPS": "0,14966,0",
    "DIDMNG.GENERAL.AVG_ATTENUATION": "0,492,0",
    "DIDMNG.GENERAL.WIRE_LENGTH": "0,39,0",
    "FLOWMONITOR.INFO.XPUT_INDICATOR": "152",
    "QOS.STATS.G9962_DESC": "Bytes_TX, Bytes_RX, BLOCKS_RTX",
    "QOS.STATS.G9962": "1632326469180,4714267293720,7",
    "QOS.STATS.RX_LLC_ERRORS_DESC": "LLC_CRC_ERRORS, LLC_CIPHER_MIC_ERRORS",
    "QOS.STATS.RX_LLC_ERRORS": "0,0",
    "QOS.STATS.CHANNEL_INFO_DESC": "First Time, Adapt End KO",
    "QOS.STATS.CHANNEL_INFO": "5,6,0,0",  # more values than names, as on the real one
    "ETHIFDRIVER.STATS.INFO_DESC": "TIMER, MSECS, ETHB Tx bytes",
    "ETHIFDRIVER.STATS.INFO": "1,2,3",
    "MASTERSELECTION.STATS.INFO": "1,2,101",
}


class FakeAdapter(BaseHTTPRequestHandler):
    def answer(self, *lines):
        body = "\r\n".join(lines).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers["Content-Type"] != "application/x-www-form-urlencoded":
            return self.answer("<html>the web page</html>")
        query = dict(parse_qsl(urlsplit(self.path).query, keep_blank_values=True))
        if query.pop("_t", None) != "to+ken=":
            return self.answer("ERROR=004")
        if self.server.broken_key in query:
            return self.answer("ERROR=009")
        self.answer("ERROR=000", *(f"{key}={VALUES[key]}" for key in query))

    def do_POST(self):
        form = dict(parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        if "TPLINK.GENERAL.LOGIN_PASSWORD" in form:
            self.server.logins += 1
            if self.server.busy:
                return self.answer("ERROR=008")
            good = hashlib.md5(PASSWORD.encode()).hexdigest()
            if form["TPLINK.GENERAL.LOGIN_PASSWORD"] != good:
                return self.answer("ERROR=006")
            return self.answer("ERROR=000", "TOKEN=to+ken=")
        if form["COMMAND"] == "logout":
            self.server.logouts += 1
            return self.answer("ERROR=000")
        self.answer("ERROR=000", "PORT1=6", "PORT2=0")

    def log_message(self, *args):
        pass


class ExporterTest(unittest.TestCase):
    def setUp(self):
        self.fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeAdapter)
        self.fake.logins = self.fake.logouts = 0
        self.fake.busy = False
        self.fake.broken_key = None
        threading.Thread(target=self.fake.serve_forever, daemon=True).start()
        self.addCleanup(self.fake.server_close)
        self.addCleanup(self.fake.shutdown)

    def poller(self, password=PASSWORD):
        address = f"127.0.0.1:{self.fake.server_port}"
        return exporter.Poller("office", address, password, 60, threading.Event())

    def metrics(self, poller):
        return exporter.render(poller.snapshot()).decode()

    def test_reading(self):
        poller = self.poller()
        poller.poll()
        text = self.metrics(poller)
        for line in (
            'plc_up{adapter="office"} 1',
            f'plc_link_rate_bits_per_second{{adapter="office",peer="{PEER}",direction="rx"}} 200000000',
            f'plc_link_attenuation_db{{adapter="office",peer="{PEER}"}} 49.2',
            'plc_ghn_bytes_total{adapter="office",direction="tx"} 1632326469180',
            'plc_channel_adaptations_total{adapter="office",event="failed"} 6',
            'plc_ethernet_bytes_total{adapter="office",interface="b",direction="tx"} 3',
            'plc_domain_master_losses_total{adapter="office"} 101',
            'plc_ethernet_port_speed_bits_per_second{adapter="office",port="2"} 0',
            'device_name="Device_\\"0004\\""',
        ):
            self.assertIn(line, text)
        self.assertEqual((self.fake.logins, self.fake.logouts), (1, 1))

    def test_wrong_password_is_tried_once(self):
        poller = self.poller("wrong")
        poller.run()  # returns by itself instead of trying again
        self.assertEqual(self.fake.logins, 1)
        self.assertIn('plc_password_rejected{adapter="office"} 1', self.metrics(poller))

    def test_someone_else_signed_in_is_not_a_wrong_password(self):
        self.fake.busy = True
        poller = self.poller()
        poller.poll()
        text = self.metrics(poller)
        self.assertIn('plc_up{adapter="office"} 0', text)
        self.assertIn('plc_password_rejected{adapter="office"} 0', text)
        self.assertIn('plc_poll_failures_total{adapter="office",reason="busy"} 1', text)

    def test_signs_out_after_a_failed_read(self):
        self.fake.broken_key = "QOS.STATS.G9962"
        poller = self.poller()
        poller.poll()
        self.assertEqual(self.fake.logouts, 1)
        self.assertNotIn("plc_link_rate", self.metrics(poller))

    def test_old_values_are_not_served_for_long(self):
        poller = self.poller()
        poller.poll()
        poller.last_success -= 1000
        self.assertNotIn("plc_link_rate", self.metrics(poller))


if __name__ == "__main__":
    unittest.main()
