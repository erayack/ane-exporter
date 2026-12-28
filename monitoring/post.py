"""Freeze a real ANE Lab 8-layer comparison into a self-contained Grafana CSV dashboard."""
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import NamedTemporaryFile

OUT=Path(__file__).resolve().parents[1]/".build"/"dashboards"
source={"type":"grafana-testdata-datasource","uid":"ane-archive"}
domains=["ane","cpu","gpu","dram"]
engines={"direct":"Direct ANE","coreml":"Core ML","gpu":"Metal GPU","cpu":"Accelerate CPU"}
colors={"ane":"#ADF580","direct":"#ADF580","coreml":"#58D7C9","cpu":"#65B7FC",
        "gpu":"#B4A1FF","dram":"#F5B767"}
def iso(seconds):
    return datetime.fromtimestamp(seconds,timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")

def populate(panel,header,rows):
    data="\n".join([",".join(header)]+[",".join(map(str,row)) for row in rows])
    panel["datasource"]=source
    panel["targets"]=[dict(refId="A",datasource=source,scenarioId="csv_content",csvContent=data)]

def generate(run):
    if run["status"]!="complete" or run["shape"]!="chain" or set(run["engines"])!=set(engines):
        raise ValueError("Expected complete four-engine chain run")
    trials=run["results"]
    groups={k:[r for r in trials if r["engine"]==k] for k in engines}
    if any(len(rows)!=run["rounds"] for rows in groups.values()) or not all(
            0<=r["error"]<=.01 and r.get("tflopsPerSecond") for r in trials):
        raise ValueError("Incomplete results or missing measured windows")
    report=json.loads((OUT/"post.json").read_text())
    report.update(uid="ane-results",title=run["device"]["name"]+" · 8-layer benchmark",
                  description=f'ANE Lab archive {run["id"]} · 1024 × 256 · 8 projections + ReLU. '
                    f'Medians of {run["rounds"]} passes × {run["seconds"]} s per engine. '
                    'Energy includes the system-wide CPU, GPU, DRAM and ANE domains.',
                  time={"from":iso(run["started"]),"to":iso(run["ended"])},
                  links=[],refresh="",timepicker={"hidden":True})
    panels=report["panels"]
    def summary(fn):
        return {k:median(fn(r) for r in rows) for k,rows in groups.items()}
    power=summary(lambda r:r["power"]["ane"])
    commands=summary(lambda r:r["power"]["commands"])
    throughput=summary(lambda r:r["tflops"])
    latency=summary(lambda r:r["p50"]/1e6)
    energy=summary(lambda r:sum(r["power"][d] for d in domains)*r["power"]["window"]/r["count"]*1000)
    stats=[
        ("ANE power · direct",power["direct"],"watt"),
        ("ANE commands / s · direct",commands["direct"],"short"),
        ("Throughput · ANE vs GPU",throughput["direct"]/throughput["gpu"],"suffix:×"),
        ("Evals per joule · ANE vs GPU",energy["gpu"]/energy["direct"],"suffix:×")]
    for panel,(title,value,unit) in zip(panels,stats):
        panel["title"]=title
        panel["fieldConfig"]["defaults"].update(unit=unit,decimals=2)
        populate(panel,["Value"],[[value]])
    panels[4]["title"]=run["device"]["name"]+"  ·  Power by domain"
    populate(panels[4],["time"]+[d.upper() for d in domains],
             [[round(s["time"]*1000)]+[s[d] for d in domains] for s in run["trace"]])
    chart=panels[5]
    chart["title"]="8 layers  ·  Evaluations per second"
    chart["fieldConfig"]["overrides"]=[
        dict(matcher=dict(id="byName",options=name),properties=[dict(id="color",value=dict(mode="fixed",fixedColor=colors[k]))])
        for k,name in engines.items()]
    chart["fieldConfig"]["defaults"].update(unit="none",decimals=0)
    chart["fieldConfig"]["defaults"]["custom"].update(drawStyle="bars",fillOpacity=85,
            barWidthFactor=0.93,barAlignment=-1,lineWidth=0,gradientMode="opacity")
    windows=[]
    for r in trials:
        start=r["measuredEnd"]-r["elapsed"]
        for offset,tflops in enumerate(r["tflopsPerSecond"],1):
            # One evaluation = 2 * C^2 * positions * layers operations. Each
            # recorded window ends on an evaluation boundary, near integer seconds.
            rate=tflops*1e12/(2*1024**2*256*8)
            windows.append([round((start+offset)*1000)]+[rate if k==r["engine"] else "" for k in engines])
    populate(chart,["time",*engines.values()],windows)
    for panel,values in zip(panels[6:],[throughput,latency,energy]):
        populate(panel,list(engines.values()),[list(values.values())])
    panels[8]["fieldConfig"]["defaults"].update(unit="suffix: mJ")
    panels[8]["title"]="8 layers  ·  System energy / evaluation"
    # The dashboards directory is provisioned for anonymous Grafana viewers.
    path=OUT.parent/"staged"/"results.json"
    path.parent.mkdir(mode=0o700,exist_ok=True)
    data=json.dumps(report,indent=2)+"\n"
    with NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as tmp:
        tmp.write(data)
    Path(tmp.name).replace(path)
    print(path,stats,throughput,latency,energy,len(windows))

if __name__=="__main__":
    generate(json.loads(Path(sys.argv[1]).read_text()))
