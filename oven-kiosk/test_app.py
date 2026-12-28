import unittest
import time
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from app import create_app, Demo, Influx, summarize, csv_rows, iso

class Tests(unittest.TestCase):
    def test_csv_and_sample_state(self):
        now=1700001000
        def row(t,field,value,oven="1"):
            return {"_field":field,"_value":str(value),"_time":iso(t),"oven":oven}
        rows=[row(now-20,"temperature_f",352.5),row(now-20,"valid","true"),
              row(now-10,"valid","false"),row(now-10,"temperature_f",333),
              row(now-10,"fault",1),row(now-2000,"setpoint_f",350),
              row(now-5,"setpoint_f",360)]
        out=summarize(rows,now-1800,now)
        a,b=out["ovens"]
        self.assertEqual(a["series"],[[now-20,352.5],[now-10,None]])
        self.assertEqual(a["status"],"fault")
        self.assertEqual(a["target"],360)
        self.assertEqual(b["status"],"no_data")
        raw="#datatype,string,long,dateTime:RFC3339,string,string,string\n,result,table,_time,_field,_value,oven\n,,0,2023-11-14T00:00:00Z,valid,true,1\n"
        self.assertEqual(list(csv_rows(raw))[0]["_value"],"true")
        stale=summarize([row(now-300,"valid","true"),row(now-300,"temperature_f",350)],now-1800,now)
        self.assertEqual(stale["ovens"][0]["status"],"stale")
    def test_slow_modes(self):
        now=1700010000
        def row(t,field,value):
            return {"_field":field,"_value":str(value),"_time":iso(t),"oven":"1"}
        for mode,period,age in [(3,300,400),(4,1800,1700)]:
            t=now-age
            rows=[row(t,"valid","true"),row(t,"temperature_f",95),row(t,"mode",mode)]
            o=summarize(rows,now-900,now)["ovens"][0]
            self.assertEqual(o["status"],"live")
            self.assertEqual(o["latest"],[t,95])
            if age>900:self.assertFalse(o["series"])
            self.assertEqual(summarize(rows,now-900,now+2*period+16)["ovens"][0]["status"],"stale")
        rows=[]
        for i,t in enumerate((now-1800,now-10)):
            for field,value in (("valid","true"),("temperature_f",95),("session",10),("sequence",i+1)):
                rows.append(row(t,field,value))
        self.assertEqual(summarize(rows,now-3600,now)["ovens"][0]["gaps"],[])
        rows[-1]["_value"]="3"
        self.assertEqual(summarize(rows,now-3600,now)["ovens"][0]["gaps"],[now-10])
    def test_demo_routes(self):
        client=TestClient(create_app(Demo()))
        self.assertEqual(client.get("/").status_code,200)
        self.assertEqual(client.get("/static/d3.v5.min.js").status_code,200)
        self.assertTrue(client.get("/api/dashboard").json()["demo"])
        self.assertEqual(client.post("/api/setpoint",json={"oven":"1","target_f":375}).status_code,200)
        self.assertEqual(client.get("/api/dashboard").json()["ovens"][0]["target"],375)
        self.assertEqual(client.post("/api/setpoint",json={"oven":"2","target_f":0}).status_code,200)
        self.assertEqual(client.get("/api/dashboard").json()["ovens"][1]["target"],0)
        for v in [-1,50,601]:
            self.assertGreaterEqual(client.post("/api/setpoint",json={"oven":"1","target_f":v}).status_code,400)
        self.assertEqual(client.get("/api/dashboard?minutes=7").status_code,400)
        self.assertEqual(client.post("/api/setpoint",json={"oven":"1","target_f":350},headers={"Origin":"http://untrusted.invalid"}).status_code,403)
    def test_influx_requests(self):
        env={"PARTICLE_DEVICE_ID":"a"*24,"INFLUX_READ_TOKEN":"reader","INFLUX_SETPOINT_WRITE_TOKEN":"writer"}
        db=Influx(env)
        with patch("app.HTTP.open") as opener:
            res=opener.return_value.__enter__.return_value
            res.read.return_value=b""
            res.status=204
            db.dashboard(30,time.time())
            read_request=opener.call_args.args[0]
            self.assertEqual(read_request.get_header("Authorization"),"Token reader")
            self.assertIn(b'oven_temperature',read_request.data)
            self.assertIn(b'oven_setpoint',read_request.data)
            db.setpoint("1",350,1700000000)
            wr=opener.call_args.args[0]
            self.assertEqual(wr.get_header("Authorization"),"Token writer")
            self.assertIn(b"oven_setpoint,device=",wr.data)
            self.assertIn(b"setpoint_f=350.0 1700000000000",wr.data)
    def test_failures(self):
        demo=Demo()
        with patch.object(demo,"setpoint",side_effect=OSError("secret")):
            c=TestClient(create_app(demo))
            r=c.post("/api/setpoint",json={"oven":"1","target_f":350})
            self.assertEqual(r.status_code,503)
            self.assertNotIn("secret",r.text)

if __name__=="__main__":
    unittest.main()
