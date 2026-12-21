import hashlib
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from .models import Host,Sample,Rollup,AvailabilityEvent
from .history import compact_batch,history,bucket_time
from .availability import scan_offline


class HistoryTests(TestCase):
    def setUp(self):
        self.host=Host.objects.create(name='test',token_hash=hashlib.sha256(b'test').hexdigest())
        self.now=bucket_time(timezone.now(),300)+timedelta(seconds=30)
        self.client.force_login(get_user_model().objects.create_user('staff',is_staff=True))
        self.metrics=dict(cpu=1,ram=2,swap=0,disk=3,rx=4,tx=5,uptime=100,load=.1)

    def sample(self, at, metrics):
        sample=Sample.objects.create(host=self.host,metrics=metrics)
        Sample.objects.filter(pk=sample.pk).update(timestamp=at)

    @patch.dict('os.environ',{'OSPULSE_RAW_HOURS':'24','OSPULSE_MINUTE_DAYS':'7','OSPULSE_ROLLUP_DAYS':'30'})
    def test_compaction_idempotent_and_weighted(self):
        at=bucket_time(self.now-timedelta(days=2),300)
        self.sample(at,{'cpu':20,'ram':50})
        self.sample(at+timedelta(seconds=10),{'cpu':40})
        self.sample(self.now-timedelta(seconds=5),{'cpu':90})
        self.assertEqual(compact_batch(self.now,limit=1),1)
        self.assertEqual(compact_batch(self.now,limit=1),1)
        self.assertEqual(compact_batch(self.now,limit=1),0)
        self.assertEqual(Sample.objects.count(),1)
        self.assertEqual(Rollup.objects.count(),2)
        stats=Rollup.objects.get(seconds=300).stats
        self.assertEqual(stats['cpu'],{'sum':60,'count':2,'min':20,'max':40})
        self.assertEqual(stats['ram']['count'],1)
        for period in ('7d','30d'):
            points=history(self.host,period,self.now)['points']
            self.assertEqual(points[0]['metrics']['cpu']['avg'],30)
            self.assertEqual(points[0]['metrics']['ram']['count'],1)
            self.assertEqual(points[-1]['metrics']['cpu']['avg'],90)
        self.assertEqual(len(history(self.host,'10m',self.now)['points']),1)

    @patch.dict('os.environ',{'OSPULSE_RAW_HOURS':'24','OSPULSE_MINUTE_DAYS':'7','OSPULSE_ROLLUP_DAYS':'30'})
    def test_retention_and_rollback(self):
        self.sample(self.now-timedelta(days=31),{'cpu':10})
        with patch.object(Rollup,'save',side_effect=RuntimeError('test')):
            with self.assertRaises(RuntimeError):
                compact_batch(self.now)
        self.assertEqual(Sample.objects.count(),1)
        self.assertEqual(Rollup.objects.count(),0)
        self.assertEqual(compact_batch(self.now),1)
        self.assertEqual(Rollup.objects.count(),0)
        self.assertTrue(Host.objects.filter(pk=self.host.pk).exists())

    def ingest(self,**extra):
        return self.client.post('/api/ingest/',{**self.metrics,**extra},content_type='application/json',HTTP_AUTHORIZATION='Bearer test')

    def test_devices_ingest_validation_and_history(self):
        devices={'disk:sda':{'r':2,'w':1,'rb':4096,'wb':2048},'iface:eth0':{'rx':1024,'tx':512,'err':0}}
        self.assertEqual(self.ingest(devices=devices).status_code,200)
        self.host.refresh_from_db()
        self.assertEqual(self.host.latest['devices'],devices)
        self.assertEqual(Sample.objects.order_by('-pk').first().metrics['devices'],devices)
        point=self.client.get(f'/api/hosts/{self.host.pk}/history/?period=1h').json()['points'][-1]
        self.assertEqual(point['devices']['disk:sda']['rb']['avg'],4096)
        self.assertEqual(point['devices']['iface:eth0']['err']['avg'],0)
        # Old agents without the devices key keep working.
        self.assertEqual(self.ingest().status_code,200)
        for bad in ({'disk:sda':{'r':1,'w':1,'rb':1,'wb':1,'extra':2}},
                    {'disk:../etc':{'r':1,'w':1,'rb':1,'wb':1}},
                    {'iface:eth0':{'rx':1,'tx':1}},
                    {'disk:sda':{'r':-1,'w':1,'rb':1,'wb':1}},
                    {'disk:sda':'row'},
                    'not-a-dict',
                    {f'disk:d{i}':{'r':0,'w':0,'rb':0,'wb':0} for i in range(97)}):
            self.assertEqual(self.ingest(devices=bad).status_code,400)
        at_most={f'disk:d{i}':{'r':0,'w':0,'rb':0,'wb':0} for i in range(96)}
        self.assertEqual(self.ingest(devices=at_most).status_code,200)

    @patch.dict('os.environ',{'OSPULSE_RAW_HOURS':'24','OSPULSE_MINUTE_DAYS':'7','OSPULSE_ROLLUP_DAYS':'30'})
    def test_devices_rollup_aggregation(self):
        at=bucket_time(self.now-timedelta(days=2),300)
        self.sample(at,{'cpu':1,'devices':{'disk:sda':{'r':10,'w':2,'rb':100,'wb':50},'iface:eth0':{'rx':5,'tx':6,'err':0}}})
        self.sample(at+timedelta(seconds=10),{'cpu':1,'devices':{'disk:sda':{'r':20,'w':4,'rb':300,'wb':150}}})
        self.assertEqual(compact_batch(self.now),2)
        stats=Rollup.objects.get(seconds=300).stats
        self.assertEqual(stats['devices']['disk:sda']['r'],{'sum':30,'count':2,'min':10,'max':20})
        self.assertEqual(stats['devices']['iface:eth0']['err']['count'],1)
        # Rollup retention bounds the storage; devices ride the same policy.
        points=history(self.host,'30d',self.now)['points']
        self.assertEqual(points[0]['devices']['disk:sda']['rb']['avg'],200)

    def test_extended_and_availability(self):
        self.assertEqual(self.ingest(inventory={'cpu_model':'CPU','ram_total':100},disks=[{'mount':'/','percent':0}],interfaces=[{'name':'eth0','rx':None,'up':True}]).status_code,200)
        self.assertEqual(self.ingest().status_code,200)
        self.host.refresh_from_db()
        self.assertEqual(self.host.inventory['ram_total'],100)
        self.assertNotIn('interfaces',self.host.latest)
        self.assertEqual(AvailabilityEvent.objects.count(),1)
        self.assertEqual(self.ingest(disks=[{'percent':101}]).status_code,400)
        old=timezone.now()-timedelta(seconds=35)
        AvailabilityEvent.objects.filter(host=self.host).update(timestamp=old)
        Host.objects.filter(pk=self.host.pk).update(last_seen=old)
        scan_offline()
        scan_offline()
        self.assertEqual(self.ingest().status_code,200)
        events=self.client.get(f'/api/hosts/{self.host.pk}/availability/').json()
        self.assertEqual([e['online'] for e in events],[True,False,True])
        self.assertEqual(self.client.get(f'/api/hosts/{self.host.pk}/history/?period=bad').status_code,400)
        self.assertEqual(self.client.get(f'/api/hosts/{self.host.pk}/history/?period=1h').status_code,200)
