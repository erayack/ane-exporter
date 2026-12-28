import http.client
from pathlib import Path
import socket
import subprocess
import time
import unittest

BIN=Path(__file__).resolve().parents[1]/".build"/"ane-exporter"


def parse(data):
    rows=[line.rsplit(" ",1) for line in data.splitlines() if not line.startswith("#")]
    values={key:float(value) for key,value in rows}
    if len(values)!=len(rows):
        raise AssertionError("duplicate samples")
    return values


class ExporterTests(unittest.TestCase):
    def test_one_window(self):
        data=subprocess.check_output([BIN,"--once","--interval-ms","200"],text=True)
        m=parse(data)
        self.assertEqual(m["ane_exporter_sample_success"],1)
        self.assertEqual(m["ane_exporter_samples_total"],1)
        self.assertGreater(m["ane_exporter_window_seconds"],.18)
        self.assertGreater(m["apple_memory_total_bytes"],0)
        self.assertIn(m["apple_thermal_state"],range(4))
        for k,v in m.items():
            if k.startswith("apple_soc_power_watts"):
                key=k.replace("power_watts","energy_joules_total")
                self.assertAlmostEqual(m[key],v*m["ane_exporter_window_seconds"],places=7)
            if k.endswith("_total") or "_total{" in k:
                self.assertGreaterEqual(v,0)

    def test_reject_invalid_settings(self):
        for args in [["--interval-ms","0"],["--port","65536"],["--interval-ms","100foo"]]:
            self.assertEqual(subprocess.run([BIN]+args,stderr=subprocess.DEVNULL).returncode,2)

    def test_http_and_stalled_reader(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            addr=sock.getsockname()
        p=subprocess.Popen([BIN,"--port",str(addr[1]),"--interval-ms","200"],stderr=subprocess.DEVNULL)
        try:
            def get(path="/metrics"):
                conn=http.client.HTTPConnection(*addr,timeout=2)
                try:
                    conn.request("GET",path)
                    response=conn.getresponse()
                    return response.status,response.read().decode()
                finally:
                    conn.close()
            for _ in range(50):
                time.sleep(.05)
                try:
                    status,data=get()
                    if parse(data)["ane_exporter_sample_success"]: break
                except ConnectionRefusedError:
                    pass
            else:
                self.fail("no valid sample")
            self.assertEqual(status,200)
            self.assertEqual(get("/")[0],404)
            before=parse(data)
            with socket.create_connection(addr,timeout=2) as stalled:
                stalled.sendall(b"GET /metrics HTTP/1.1\r\n")
                time.sleep(.55)
                after=parse(get()[1])
            self.assertGreater(after["ane_exporter_samples_total"],before["ane_exporter_samples_total"])
            for key in before:
                if key.endswith("_total") or "_total{" in key:
                    self.assertGreaterEqual(after[key],before[key])
        finally:
            p.terminate()
            p.wait(timeout=3)
