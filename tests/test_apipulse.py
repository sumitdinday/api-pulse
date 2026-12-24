import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
import httpx
from apipulse.main import create_app, endpoint
from apipulse import store

class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.db=Path(self.temp.name)/"test.db"
        self.status={"catalog":200,"checkout":200,"identity":200}
        async def checker(port,path):
            status=self.status[path.rsplit("/",1)[1]]
            return {"healthy":200<=status<300,"status_code":status,"latency_ms":12.3,"error":None if status==200 else f"HTTP {status}"}
        self.checker=checker
        self.app=create_app(self.db,checker=checker,scheduler=False)
        self.client=TestClient(self.app)
    def tearDown(self):
        self.client.close()
        self.temp.cleanup()
    def run_check(self):
        r=self.client.post("/api/checks/run")
        self.assertEqual(r.status_code,200)
        return r.json()
    def test_entrypoint_static_docs_and_health(self):
        for path in ("/","/style.css","/app.js","/docs","/openapi.json","/api/health"):
            self.assertEqual(self.client.get(path).status_code,200,path)
        self.assertIn("API Pulse",self.client.get("/").text)
    def test_initial_unknown_no_fake_data(self):
        d=self.client.get("/api/dashboard").json()
        self.assertEqual(d["mode"],"local-demo")
        self.assertEqual(d["summary"]["total"],3)
        self.assertTrue(all(m["status"]=="unknown" and m["uptime_pct"] is None for m in d["monitors"]))
    def test_success_all_metrics(self):
        d=self.run_check()
        self.assertEqual(d["summary"]["up"],3)
        for m in d["monitors"]:
            self.assertEqual(m["uptime_pct"],100.0)
            self.assertEqual(m["avg_latency_ms"],12.3)
            self.assertEqual(m["sample_count"],1)
    def test_repeated_failure_one_incident(self):
        self.status["checkout"]=503
        self.run_check(); d=self.run_check()
        self.assertEqual(d["summary"]["down"],1)
        self.assertEqual(d["summary"]["open_incidents"],1)
        self.assertEqual(len(d["incidents"]),1)
        self.assertEqual(d["incidents"][0]["cause"],"HTTP 503")
    def test_recovery_resolves_and_recurrence_new_incident(self):
        self.status["checkout"]=503
        self.run_check()
        self.status["checkout"]=200
        d=self.run_check()
        self.assertEqual(d["summary"]["open_incidents"],0)
        self.assertIsNotNone(d["incidents"][0]["resolved_at"])
        self.status["checkout"]=503
        d=self.run_check()
        self.assertEqual(len(d["incidents"]),2)
        self.assertEqual(d["summary"]["open_incidents"],1)
    def test_rolling_window_caps_30_and_latency_excludes_failures(self):
        for i in range(31):
            store.record(self.db,"catalog",healthy=False,status_code=503,latency_ms=900,error="HTTP 503")
        store.record(self.db,"catalog",healthy=True,status_code=200,latency_ms=10,error=None)
        m=next(m for m in store.dashboard(self.db)["monitors"] if m["id"]=="catalog")
        self.assertEqual(m["sample_count"],30)
        self.assertEqual(m["uptime_pct"],3.3)
        self.assertEqual(m["avg_latency_ms"],10)
        self.assertEqual(len(m["history"]),30)
    def test_fixture_controls_response_status(self):
        self.assertEqual(self.client.get("/fixtures/catalog").status_code,200)
        self.assertEqual(self.client.post("/api/fixtures/catalog",json={"state":"down"}).status_code,200)
        self.assertEqual(self.client.get("/fixtures/catalog").status_code,503)
        self.client.post("/api/fixtures/catalog",json={"state":"up"})
        self.assertEqual(self.client.get("/fixtures/catalog").status_code,200)
    def test_validation_unknown_and_invalid_state(self):
        self.assertEqual(self.client.get("/api/monitors/missing/checks").status_code,404)
        self.assertEqual(self.client.post("/api/fixtures/missing",json={"state":"up"}).status_code,404)
        self.assertEqual(self.client.post("/api/fixtures/catalog",json={"state":"maybe"}).status_code,422)
        self.assertEqual(self.client.get("/api/monitors/catalog/checks?limit=999").status_code,422)
    def test_persistence_restart(self):
        self.status["catalog"]=503
        self.run_check()
        new=TestClient(create_app(self.db,checker=self.checker,scheduler=False))
        try:
            d=new.get("/api/dashboard").json()
            self.assertEqual(d["summary"]["open_incidents"],1)
            self.assertEqual(len(new.get("/api/monitors/catalog/checks").json()),1)
        finally: new.close()
    def test_allowlist_blocks_arbitrary_destinations(self):
        self.assertEqual(endpoint(8000,"/fixtures/catalog"),"http://127.0.0.1:8000/fixtures/catalog")
        for path in ("https://example.com","//127.0.0.1","/fixtures/catalog?x=1","/fixtures/../other","/unknown"):
            with self.assertRaises(ValueError): endpoint(8000,path)
        for port in (0,65536,"8000"):
            with self.assertRaises(ValueError): endpoint(port,"/fixtures/catalog")
    def test_unexpected_probe_exception_becomes_failure(self):
        async def broken(port,path): raise RuntimeError("boom")
        client=TestClient(create_app(self.db,checker=broken,scheduler=False))
        d=client.post("/api/checks/run").json()
        self.assertEqual(d["summary"]["down"],3)
        self.assertEqual(d["summary"]["open_incidents"],3)
        self.assertTrue(all(m["latest"]["error"]=="Probe failed unexpectedly" for m in d["monitors"]))
        client.close()

class LiveHTTPTests(unittest.TestCase):
    def test_live_http_scheduler_incident_and_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0))
                port = sock.getsockname()[1]
            env = dict(os.environ,APIPULSE_DB=str(Path(folder)/"live.db"),
                       APIPULSE_PORT=str(port),APIPULSE_INTERVAL="1")
            proc=subprocess.Popen([sys.executable,"-m","uvicorn","apipulse.main:app","--host","127.0.0.1","--port",str(port),"--log-level","error"],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}",trust_env=False,timeout=5) as client:
                    def wait_for(predicate):
                        deadline=time.monotonic()+12
                        while time.monotonic()<deadline:
                            try:
                                result=client.get("/api/dashboard")
                                if result.is_success:
                                    data=result.json()
                                    if predicate(data): return data
                            except httpx.RequestError: pass
                            time.sleep(.15)
                        self.fail("Dashboard didn't reach expected state")
                    d=wait_for(lambda data:data["summary"]["up"]==3)
                    self.assertTrue(all(m["latest"]["status_code"]==200 and m["latest"]["latency_ms"]>0 for m in d["monitors"]))
                    self.assertEqual(client.post("/api/fixtures/checkout",json={"state":"down"}).status_code,200)
                    d=wait_for(lambda data:data["summary"]["down"]==1)
                    self.assertEqual(d["summary"]["open_incidents"],1)
                    self.assertEqual(d["incidents"][0]["cause"],"HTTP 503")
                    self.assertEqual(client.post("/api/fixtures/checkout",json={"state":"up"}).status_code,200)
                    d=wait_for(lambda data:data["summary"]["up"]==3 and data["summary"]["open_incidents"]==0)
                    self.assertIsNotNone(d["incidents"][0]["resolved_at"])
                    self.assertEqual(client.get("/").status_code,200)
            finally:
                proc.terminate()
                try: proc.communicate(timeout=5)
                except subprocess.TimeoutExpired: proc.kill();proc.communicate()

if __name__=="__main__": unittest.main()
