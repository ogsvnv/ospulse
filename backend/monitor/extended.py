import math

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

def extended(data):
    inventory_schema={**dict.fromkeys(('cpu_model','distribution','kernel','architecture'),string),
                      **dict.fromkeys(('physical_cores','logical_cores','ram_total','swap_total'),number)}
    disk_schema={**dict.fromkeys(('device','mount','fstype'),string),
                 **dict.fromkeys(('total','used','free'),number),'percent':lambda v:number(v,100)}
    interface_schema={'name':string,'up':lambda v:type(v) is bool,
                      **dict.fromkeys(('rx','tx','errors_in','errors_out'),number)}
    updates={}
    if 'inventory' in data:
        updates['inventory']=clean_object(data['inventory'],inventory_schema)
    if 'disks' in data:
        updates['disks']=clean_list(data['disks'],disk_schema,64)
    if 'interfaces' in data:
        updates['interfaces']=clean_list(data['interfaces'],interface_schema,128)
    return updates
