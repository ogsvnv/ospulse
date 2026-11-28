import json,os,platform,time,urllib.request,urllib.error,psutil
from pathlib import Path
def run():
    config=json.loads(Path(os.getenv('OSPULSE_CONFIG','/etc/ospulse/agent.json')).read_text())
    url=config['url'].rstrip('/')+'/api/ingest/'
    if not url.startswith('https://') and not config.get('allow_http',False): raise ValueError('HTTPS required')
    old=psutil.net_io_counters(); started=time.monotonic()
    psutil.cpu_percent()
    while True:
        time.sleep(5)
        now=time.monotonic(); net=psutil.net_io_counters(); elapsed=now-started
        metrics=dict(cpu=psutil.cpu_percent(),ram=psutil.virtual_memory().percent,swap=psutil.swap_memory().percent,disk=psutil.disk_usage('/').percent,rx=max(0,net.bytes_recv-old.bytes_recv)/elapsed,tx=max(0,net.bytes_sent-old.bytes_sent)/elapsed,uptime=max(0,time.time()-psutil.boot_time()),load=os.getloadavg()[0],os=platform.platform())
        old,started=net,now
        req=urllib.request.Request(url,json.dumps(metrics).encode(),{'Authorization':'Bearer '+config['token'],'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req,timeout=10) as r: r.read()
        except (OSError,urllib.error.URLError) as exc: print('Upload failed:',type(exc).__name__,flush=True)
if __name__=='__main__': run()
