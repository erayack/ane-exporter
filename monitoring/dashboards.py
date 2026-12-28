"""Generate classic Grafana dashboards locally. Not part of the exporter binary."""
import json
from pathlib import Path

OUT=Path(__file__).resolve().parents[1]/".build"/"dashboards"
OUT.mkdir(exist_ok=True,parents=True)
DS={"type":"prometheus","uid":"ane-prom"}
PAGES={"overview":"Silicon overview","driver":"ANE driver","energy":"Energy","inference":"Inference"}
COLORS={"ane":"#ADF580","cpu":"#65B7FC","gpu":"#B4A1FF","dram":"#F5B767",
        "direct":"#ADF580","coreml":"#58D7C9","commands":"#ADF580","responses":"#58D7C9",
        "interrupts":"#B4A1FF","power_ups":"#65B7FC","power_downs":"#F5B767"}
panels=[]
def panel(title,xywh,queries,unit="short",kind="timeseries",dec=2,desc="",color=None,mapping=None):
    x,y,w,h=xywh
    if isinstance(queries,str):
        queries=[(queries,title)]
    targets=[dict(refId=chr(65+i),expr=q,legendFormat=name,datasource=DS,
                  instant=kind!="timeseries",range=kind=="timeseries",editorMode="code")
             for i,(q,name) in enumerate(queries)]
    config=dict(unit=unit,decimals=dec,min=0,noValue="—",color={"mode":"palette-classic"})
    options={}
    if color:
        config["color"]={"mode":"fixed","fixedColor":color}
    if mapping:
        config["mappings"]=[{"type":"value","options":{str(i):dict(text=t,color=c,index=i)
                             for i,(t,c) in enumerate(mapping)}}]
    if kind=="timeseries":
        config["custom"]=dict(drawStyle="line",lineWidth=2,fillOpacity=12,showPoints="never",
                              lineInterpolation="linear",spanNulls=False,axisColorMode="text")
        options=dict(tooltip=dict(mode="multi",sort="desc"),legend=dict(displayMode="list",
                     placement="bottom",showLegend=True,calcs=["lastNotNull","max"]))
    else:
        options=dict(reduceOptions=dict(values=False,calcs=["lastNotNull"],fields=""),
                     orientation="horizontal",colorMode="value",textMode="value" if kind=="stat" else "auto",
                     graphMode="none",displayMode="basic",showUnfilled=True,valueMode="color")
    overrides=[dict(matcher=dict(id="byName",options=name),properties=[dict(id="color",value=dict(mode="fixed",fixedColor=col))])
               for name,col in COLORS.items()]
    panels.append(dict(id=len(panels)+1,type=kind,title=title,description=desc,
                       datasource=DS,gridPos=dict(x=x,y=y,w=w,h=h),targets=targets,
                       fieldConfig=dict(defaults=config,overrides=overrides),options=options))
def save(key):
    links=[dict(type="link",title=v,url="/d/ane-"+k,icon="dashboard",keepTime=True,targetBlank=False)
           for k,v in PAGES.items() if k!=key]
    variables=[]
    if key=="inference":
        variables=[dict(name="shape",label="Fixture",type="custom",query="chain,large,medium,small,micro",
                        current=dict(text="chain",value="chain"),multi=False,includeAll=False)]
    dashboard=dict(uid="ane-"+key,title=PAGES[key],tags=["ane","apple-silicon"],schemaVersion=39,
                   editable=False,timezone="browser",refresh="5s" if variables else "2s",links=links,
                   time={"from":"now-5m","to":"now"},timepicker=dict(refresh_intervals=["2s","5s","10s","30s","1m","5m"]),
                   panels=panels,templating=dict(list=variables),graphTooltip=1)
    (OUT/(key+".json")).write_text(json.dumps(dashboard,indent=2)+"\n")
    panels.clear()

thermal=[("Nominal","green"),("Fair","yellow"),("Serious","orange"),("Critical","red")]
status=[("Offline","red"),("Online","green")]
power="apple_soc_power_watts"
energy="apple_soc_energy_joules_total"
events=["commands","responses","interrupts","power_ups","power_downs","memory_alloc_requests",
        "memory_free_requests","h2t_buffer_responses","t2h_buffer_notifications","t2h_io_commands","log_messages"]
def rates(names):
    return [(f"rate(apple_ane_{name}_total[$__rate_interval])",name) for name in names]
for i,k in enumerate(["ane","gpu","cpu","dram"]):
    panel(k.upper()+" power",(6*i,0,6,4),power+'{domain="'+k+'"}',"watt","stat",
          color=COLORS[k],desc="System-wide IOReport Energy Model estimate over the last native sample.")
panel("Power by domain · system-wide",(0,4,15,9),[(power,"{{domain}}")],"watt")
panel("ANE driver · events / s",(15,4,9,9),rates(events[:3]),dec=0,
      desc="System-wide H11ANE counters, not model predictions or utilization.")
panel("Thermal pressure",(0,13,6,4),"apple_thermal_state",kind="stat",mapping=thermal)
panel("Unified memory used",(6,13,6,4),"apple_memory_used_bytes","bytes","stat",1,
      "Internal + wired + compressed pages. Not ANE-specific memory.",COLORS["dram"])
panel("Commands / s",(12,13,6,4),rates(["commands"]),kind="stat",dec=0)
panel("Native sampler",(18,13,6,4),'up{job="ane-exporter"} * on(instance) ane_exporter_sample_success or on(instance) up{job="ane-exporter"}',
      kind="stat",mapping=status)
panel("Unified memory",(0,17,12,7),[("apple_memory_used_bytes","used"),("apple_memory_total_bytes","physical")],"bytes")
panel("Power transitions / s",(12,17,12,7),rates(events[3:5]),dec=2)
save("overview")

for i,k in enumerate(events[:4]):
    panel(k.replace("_"," ").title()+" / s",(6*i,0,6,4),rates([k]),kind="stat",dec=1)
for i,(title,keys) in enumerate([("Commands & responses",events[:2]),("Interrupts & I/O",["interrupts","t2h_io_commands"]),
        ("Driver memory requests",events[5:7]),("Power transitions",events[3:5]),
        ("Buffers & logs",[events[7],events[8],events[10]])]):
    panel(title+" / s",((i%2)*12,4+i//2*8,12,8),rates(keys))
panel("Collection timing",(12,20,12,8),[("ane_exporter_sample_duration_seconds","collection"),
      ('scrape_duration_seconds{job="ane-exporter"}',"scrape")],"s",4)
panel("Sample errors",(0,28,6,4),"ane_exporter_sample_errors_total",kind="stat",dec=0)
panel("Discarded deltas",(6,28,6,4),"ane_exporter_invalid_deltas_total",kind="stat",dec=0)
panel("ANE command channel",(12,28,6,4),"apple_ane_commands_available",kind="stat",mapping=status)
panel("ANE energy channel",(18,28,6,4),"apple_ane_energy_available",kind="stat",mapping=status)
save("driver")

ane=energy+'{domain="ane"}'
panel("ANE energy · selected range",(0,0,6,4),"increase("+ane+"[$__range])","joule","stat",2,color=COLORS["ane"])
panel("Peak sampled ANE power",(6,0,6,4),'max_over_time(apple_soc_power_watts{domain="ane"}[$__range])',"watt","stat")
panel("ANE energy share",(12,0,6,4),"sum(increase("+ane+"[$__range])) / sum(increase("+energy+"[$__range]))",
      "percentunit","stat",1,"Fraction of the four observed domains, not utilization or wall power.")
panel("Four domains · selected range",(18,0,6,4),"sum(increase("+energy+"[$__range])) / 3600","watth","stat",4)
panel("Estimated energy per domain · selected range",(0,4,10,9),[("increase("+energy+"[$__range])","{{domain}}")],"joule","bargauge")
panel("Power from cumulative energy",(10,4,14,9),[("rate("+energy+"[$__rate_interval])","{{domain}}")],"watt")
panel("ANE energy per driver command",(0,13,12,8),
      [("rate("+ane+"[$__rate_interval]) / ignoring(domain) (rate(apple_ane_commands_total[$__rate_interval]) > 0)","J / command")],
      "joule",dec=5,desc="All ANE activity divided by driver commands, not per-inference attribution. Gaps when idle.")
panel("Energy over trailing minute",(12,13,12,8),[("increase("+energy+"[1m])","{{domain}}")],"joule")
save("energy")

panel("ANE Lab",(0,0,6,4),'up{job="ane-lab"}',kind="stat",mapping=status)
panel("Benchmark status",(6,0,6,4),"ane_lab_running",kind="stat",mapping=[("Idle","blue"),("Running","green")])
panel("Full sweep age",(12,0,6,4),"time() - ane_lab_sweep_timestamp_seconds","s","stat",1)
panel("Fastest rate · selected fixture",(18,0,6,4),'max(ane_lab_sweep_evaluations_per_second{shape="$shape"})',"ops","stat",2)
for i,(title,k,u,dec) in enumerate([
    ("Effective TFLOP/s","effective_tflops","short",3),("Four-domain energy per evaluation","energy_per_eval_joules","joule",3),
    ("Latency · p50","p50_seconds","s",2),("Latency · p95","p95_seconds","s",2),
    ("Completed evaluations / s","evaluations_per_second","ops",1),("Worker footprint · after trial","worker_footprint_bytes","bytes",1),
    ("Setup · includes model loading","setup_seconds","s",2),("Worst relative L2 error","relative_error_ratio","percentunit",4)]):
    panel(title,((i%2)*12,4+i//2*7,12,7),[('ane_lab_sweep_'+k+'{shape="$shape"}',"{{engine}}")],
          u,"bargauge",dec,"Last completed full four-engine sweep, not live inference. Medians across passes, worst error. CPU is the reference.")
save("inference")

# Standalone post layout: telemetry above, the most recent 8-layer sweep below.
PAGES["post"]="Apple M4 Pro · Neural Engine"
for i,(title,query,unit,dec,col) in enumerate([
    ("Neural Engine power",'apple_soc_power_watts{domain="ane"}',"watt",2,"ane"),
    ("Driver commands / s","rate(apple_ane_commands_total[4s])","short",2,"cpu"),
    ("Interrupts / s","rate(apple_ane_interrupts_total[4s])","short",2,"gpu"),
    ("Unified memory used","apple_memory_used_bytes","bytes",1,"dram")]):
    panel(title,(i*6,0,6,4),query,unit,"stat",dec,color=COLORS[col])
panel("Apple M4 Pro  ·  Power by domain",(0,4,14,9),
      [(power+'{domain="'+d+'"}',d.upper()) for d in ("ane","cpu","gpu","dram")],"watt")
panel("Neural Engine  ·  Driver events / s",(14,4,10,9),
      [(f"rate(apple_ane_{e}_total[4s])",e.capitalize()) for e in ("commands","interrupts")],dec=1)
for p in panels[-2:]:
    p["options"]["legend"]["calcs"]=[]
    p["fieldConfig"]["defaults"]["custom"].update(fillOpacity=26,gradientMode="opacity",lineWidth=3)
    for o in p["fieldConfig"]["overrides"]:
        k=o["matcher"]["options"]
        o["matcher"]["options"]=k.upper() if k in ("ane","cpu","gpu","dram") else k.capitalize()
names={"direct":"Direct ANE","coreml":"Core ML","gpu":"Metal GPU","cpu":"Accelerate CPU"}
for i,(title,key,unit,dec) in enumerate([
    ("8 layers  ·  Throughput","effective_tflops","suffix: TFLOP/s",2),
    ("8 layers  ·  Median latency","p50_seconds","s",2),
    ("8 layers  ·  Energy per evaluation","energy_per_eval_joules","joule",2)]):
    panel(title,(8*i,13,8,7),[(f'ane_lab_sweep_{key}{{shape="chain",engine="{k}"}}',v)
          for k,v in names.items()],unit,"bargauge",dec)
    for o in panels[-1]["fieldConfig"]["overrides"]:
        k=o["matcher"]["options"]
        o["matcher"]["options"]=names.get(k,k)
save("post")
