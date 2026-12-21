import math
import re

DEVICE_KEY = re.compile(r'^(disk|iface):[A-Za-z0-9._-]{1,64}$')
DEVICE_FIELDS = {'disk': ('r', 'w', 'rb', 'wb'), 'iface': ('rx', 'tx', 'err')}
MAX_DEVICES = 96

def number(value, maximum=1e18):
    return type(value) in (int,float) and 0 <= value <= maximum and math.isfinite(value)

def string(value):
    return isinstance(value,str) and len(value)<=256 and not any(ord(c)<32 for c in value)

def clean_object(value, schema):
    if not isinstance(value,dict):
        raise ValueError
    cleaned={}
    for key, check in schema.items():
        if key in value:
            if value[key] is not None and not check(value[key]):
                raise ValueError
            cleaned[key]=value[key]
    return cleaned

def clean_list(value, schema, limit):
    if not isinstance(value,list) or len(value)>limit:
        raise ValueError
    return [clean_object(row,schema) for row in value]

def clean_devices(value):
    """Per-device rates stored in Sample.metrics and rolled up with the existing
    retention policy. Cardinality is capped; unknown devices or fields are rejected."""
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > MAX_DEVICES:
        raise ValueError
    cleaned = {}
    for key, row in value.items():
        if not isinstance(key, str) or not DEVICE_KEY.fullmatch(key) or not isinstance(row, dict):
            raise ValueError
        fields = DEVICE_FIELDS[key.split(':', 1)[0]]
        cleaned_row = {}
        for field in fields:
            item = row.get(field)
            if not number(item, 1e12):
                raise ValueError
            cleaned_row[field] = item
        if len(cleaned_row) != len(row):
            raise ValueError
        cleaned[key] = cleaned_row
    return cleaned


def extended(data):
    inventory_schema={**dict.fromkeys(('cpu_model','distribution','kernel','architecture'),string),
                      **dict.fromkeys(('physical_cores','logical_cores','ram_total','swap_total'),number)}
    disk_schema={**dict.fromkeys(('device','mount','fstype'),string),
                 **dict.fromkeys(('total','used','free'),number),'percent':lambda v:number(v,100)}
    interface_schema={'name':string,'up':lambda v:type(v) is bool,
                      **dict.fromkeys(('rx','tx','errors_in','errors_out'),number)}
    updates={}
    if 'website_probe' in data:
        if data['website_probe'] not in ('enabled','disabled'):
            raise ValueError
        updates['website_probe'] = data['website_probe']
    if 'website_probe_policy' in data:
        if data['website_probe_policy'] not in ('public','allowlist','disabled','invalid'):
            raise ValueError
        updates['website_probe_policy'] = data['website_probe_policy']
    if 'website_probe_origins' in data:
        from website_probe import parse_target
        origins = data['website_probe_origins']
        if not isinstance(origins, list) or len(origins) > 64:
            raise ValueError
        for value in origins:
            p = parse_target(value)
            if p.path or not p.port or value != p.scheme + '://' + p.netloc.lower():
                raise ValueError
        updates['website_probe_origins'] = origins
    if 'inventory' in data:
        updates['inventory']=clean_object(data['inventory'],inventory_schema)
    if 'disks' in data:
        updates['disks']=clean_list(data['disks'],disk_schema,64)
    if 'interfaces' in data:
        updates['interfaces']=clean_list(data['interfaces'],interface_schema,128)
    if 'modules' in data:
        updates['modules']=clean_modules(data['modules'])
    return updates


def temperature(value):
    return type(value) in (int,float) and -50 <= value <= 150 and math.isfinite(value)

def clean_modules(value):
    if not isinstance(value,dict):
        raise ValueError
    schemas={
        'docker': ({**dict.fromkeys(('id','name','image','state','health','started_at'),string),'restarts':number,
                    'cpu_percent':lambda v:number(v,10**6),'mem_usage_bytes':lambda v:number(v,2**50),
                    'mem_limit_bytes':lambda v:number(v,2**50),'mem_percent':lambda v:number(v,100)},256),
        'systemd': ({**dict.fromkeys(('name','load','active','sub'),string),'restarts':number},16),
        'temperatures': ({'name':string,'temp':temperature},32),
        'ssh': ({'name':string,'failed':number},4),
        'smart': ({'name':string,'model':string,'reallocated':number,'pending':number,
                   'wear':lambda v:number(v,100),'critical':lambda v:type(v) is bool},16),
        'updates': ({'name':string,'count':lambda v:number(v,10**6)},1),
        'power': ({'name':string,'type':string,'status':string,
                   'percent':lambda v:number(v,100),'online':lambda v:type(v) is bool},8),
    }
    modules={}
    for key,(schema,limit) in schemas.items():
        if key not in value:
            continue
        item=value[key]
        if not isinstance(item,dict) or item.get('status') not in ('disabled','pending','ok','unavailable','error'):
            raise ValueError
        status=item['status']
        at=item.get('collected_at')
        reason=item.get('reason','')
        if type(at) is not int or not number(at,10**12) or not string(reason):
            raise ValueError
        rows=clean_list(item.get('rows',[]),schema,limit)
        modules[key]={'status':status,'collected_at':at,'reason':reason,'rows':rows}
    return modules
