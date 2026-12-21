import hashlib
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from .models import Host, Problem, Notification, AlertSettings
from .alerts import scan_problems
from .alert_rules import SPECS, SERVER_RULES, defaults, validate_rules, observations, classify
from .telegram_delivery import encrypt, decrypt, deliver_once, claim, validate_proxy


class AlertsTests(TestCase):
    def setUp(self):
        self.now=timezone.now()
        self.host=Host.objects.create(name='wob',token_hash=hashlib.sha256(b'test').hexdigest(),
            last_seen=self.now,latest={'cpu':95,'ram':20,'swap':0,'disk':30,'rx':0,'tx':0,'uptime':1000,'load':0})
        self.recipient={'chat_id':'12345','thread_id':None,'hosts':[],'rules':[],'severity':'info','opened':True,'resolved':True,'enabled':True}
        self.cfg=AlertSettings.objects.create(pk=1,enabled=True,token_encrypted=encrypt('123456:example-token-abcdefghijklmnop'),recipients=[self.recipient])
        self.admin=get_user_model().objects.create_superuser('admin',password='testpassword')
        self.client.force_login(self.admin)

    def sample(self,seconds,**values):
        self.host.last_seen=self.now+timedelta(seconds=seconds)
        self.host.latest={**self.host.latest,**values}
        self.host.save(update_fields=['last_seen','latest'])
        scan_problems(self.host.last_seen)

    def test_threshold_duration_hysteresis_and_recovery(self):
        self.sample(0)
        self.assertEqual(Problem.objects.get(rule='cpu').state,'pending')
        self.sample(30)
        self.assertFalse(Notification.objects.exists())
        self.sample(60)
        p=Problem.objects.get(rule='cpu')
        self.assertEqual(p.state,'active')
        self.assertEqual(Notification.objects.filter(problem=p,kind='opened').count(),1)
        self.sample(65,cpu=85)
        self.sample(70,cpu=90)
        self.assertEqual(Notification.objects.filter(problem=p).count(),1)
        self.sample(75,cpu=80)
        p.refresh_from_db()
        self.assertEqual(p.state,'resolved')
        self.assertEqual(Notification.objects.filter(problem=p,kind='resolved').count(),1)
        self.sample(80,cpu=80)
        self.assertEqual(Problem.objects.filter(rule='cpu').count(),1)

    def test_offline_waiting_and_recovery(self):
        self.host.latest['cpu']=1
        self.host.save()
        Host.objects.create(name='waiting',token_hash='waiting')
        scan_problems(self.now)
        self.assertFalse(Problem.objects.exists())
        scan_problems(self.now+timedelta(seconds=31))
        scan_problems(self.now+timedelta(seconds=40))
        self.assertEqual(Problem.objects.filter(rule='offline',state='active').count(),1)
        self.assertEqual(Notification.objects.filter(kind='opened').count(),1)
        self.sample(45)
        self.assertEqual(Problem.objects.get(rule='offline').state,'resolved')
        self.assertEqual(Notification.objects.filter(kind='resolved').count(),1)

    def test_missing_does_not_resolve_and_pending_reset(self):
        self.sample(0)
        self.sample(60)
        self.sample(65,cpu=None)
        self.assertEqual(Problem.objects.get(rule='cpu').state,'active')
        self.sample(70,cpu=0)
        self.assertEqual(Problem.objects.get(rule='cpu').state,'resolved')

    def test_host_override_and_target_selection(self):
        self.cfg.host_rules={str(self.host.pk):{'cpu':{'enabled':False},'interface_down':{**defaults()['interface_down'],'enabled':True,'targets':['eth0'],'duration':0}}}
        self.cfg.save()
        self.sample(0,interfaces=[{'name':'eth0','up':False},{'name':'eth1','up':False}])
        self.assertEqual(list(Problem.objects.values_list('rule','target')), [('interface_down','eth0')])

    def test_temperature_rule_lifecycle_and_targets(self):
        self.cfg.rules={'temperature_high':{'enabled':True,'duration':0}}
        self.cfg.save()
        hot={'temperatures':{'status':'ok','collected_at':int(self.now.timestamp()),'rows':[{'name':'coretemp/temp1','temp':85},{'name':'nvme/temp1','temp':40}]}}
        self.sample(0,modules=hot)
        self.assertEqual(list(Problem.objects.filter(rule='temperature_high').values_list('target','state')), [('coretemp/temp1','active')])
        cool={**hot,'temperatures':{'status':'ok','collected_at':int((self.now+timedelta(seconds=60)).timestamp()),'rows':[{'name':'coretemp/temp1','temp':65},{'name':'nvme/temp1','temp':40}]}}
        self.sample(60,modules=cool)
        self.assertEqual(Problem.objects.get(rule='temperature_high').state,'resolved')
        # Sensor named in targets only alerts on that sensor; missing data never resolves.
        self.cfg.rules={'temperature_high':{'enabled':True,'duration':0,'targets':['nvme/temp1']}}
        self.cfg.save()
        self.sample(120,modules={'temperatures':{'status':'ok','collected_at':int((self.now+timedelta(seconds=120)).timestamp()),'rows':[{'name':'coretemp/temp1','temp':90}]}})
        self.assertFalse(Problem.objects.filter(rule='temperature_high',state__in=['pending','active']).exists())
        self.sample(180,modules={'temperatures':{'status':'unavailable','collected_at':int((self.now+timedelta(seconds=180)).timestamp()),'reason':'no_sensors','rows':[]}})
        self.assertEqual(Problem.objects.get(rule='temperature_high').state,'resolved')

    def test_smart_rule_lifecycle_and_targets(self):
        self.cfg.rules={'disk_pending':{'enabled':True,'duration':0}}
        self.cfg.save()
        sick={'smart':{'status':'ok','collected_at':int(self.now.timestamp()),'rows':[
            {'name':'sda','model':'','reallocated':0,'pending':2,'wear':None,'critical':False},
            {'name':'nvme0n1','model':'','reallocated':None,'pending':None,'wear':None,'critical':False}]}}
        self.sample(0,modules=sick)
        self.assertEqual(list(Problem.objects.filter(rule='disk_pending').values_list('target','state')), [('sda','active')])
        # Pending sectors can recover when the sector is successfully remapped.
        healed={'smart':{'status':'ok','collected_at':int((self.now+timedelta(seconds=60)).timestamp()),'rows':[
            {'name':'sda','model':'','reallocated':0,'pending':0,'wear':None,'critical':False},
            {'name':'nvme0n1','model':'','reallocated':None,'pending':None,'wear':None,'critical':False}]}}
        self.sample(60,modules=healed)
        self.assertEqual(Problem.objects.get(rule='disk_pending').state,'resolved')
        # Only disks named in targets alert; a missing disk never resolves or invents problems.
        self.cfg.rules={'disk_smart_critical':{'enabled':True,'duration':0,'targets':['nvme0n1']}}
        self.cfg.save()
        self.sample(120,modules={'smart':{'status':'ok','collected_at':int((self.now+timedelta(seconds=120)).timestamp()),'rows':[
            {'name':'sda','model':'','reallocated':0,'pending':0,'wear':None,'critical':True}]}})
        self.assertFalse(Problem.objects.filter(rule='disk_smart_critical',state__in=['pending','active']).exists())
        self.sample(180,modules={'smart':{'status':'ok','collected_at':int((self.now+timedelta(seconds=180)).timestamp()),'rows':[
            {'name':'nvme0n1','model':'','reallocated':None,'pending':None,'wear':None,'critical':True}]}})
        self.assertEqual(list(Problem.objects.filter(rule='disk_smart_critical').values_list('target','state')), [('nvme0n1','active')])

    def test_updates_rule_lifecycle(self):
        self.cfg.rules={'os_updates_available':{'enabled':True,'duration':0}}
        self.cfg.save()
        updates={'updates':{'status':'ok','collected_at':int(self.now.timestamp()),'rows':[{'name':'updates','count':7}]}}
        self.sample(0,modules=updates)
        self.assertEqual(list(Problem.objects.filter(rule='os_updates_available').values_list('target','state')), [('updates','active')])
        # Updating the packages clears the counter and resolves the problem.
        healed={'updates':{'status':'ok','collected_at':int((self.now+timedelta(seconds=60)).timestamp()),'rows':[{'name':'updates','count':0}]}}
        self.sample(60,modules=healed)
        self.assertEqual(Problem.objects.get(rule='os_updates_available').state,'resolved')
        # A module that cannot be read never invents a zero and never resolves.
        self.cfg.rules={'os_updates_available':{'enabled':True,'duration':0}}
        self.cfg.save()
        self.sample(120,modules={'updates':{'status':'ok','collected_at':int((self.now+timedelta(seconds=120)).timestamp()),'rows':[{'name':'updates','count':3}]}})
        self.sample(180,modules={'updates':{'status':'unavailable','collected_at':int((self.now+timedelta(seconds=180)).timestamp()),'reason':'check_failed','rows':[]}})
        self.assertEqual(list(Problem.objects.filter(rule='os_updates_available',state__in=['pending','active']).values_list('target','state')), [('updates','active')])

    def test_power_rule_lifecycle(self):
        self.cfg.rules={'battery_low':{'enabled':True,'duration':0,'targets':['BAT0']},
                        'power_lost':{'enabled':True,'duration':0,'targets':['BAT0']}}
        self.cfg.save()
        discharging={'power':{'status':'ok','collected_at':int(self.now.timestamp()),'rows':[
            {'name':'BAT0','type':'Battery','status':'Discharging','percent':15},
            {'name':'ADP1','type':'Mains','status':'','online':False}]}}
        self.sample(0,modules=discharging)
        self.assertEqual(list(Problem.objects.filter(rule='battery_low').values_list('target','state')), [('BAT0','active')])
        self.assertEqual(list(Problem.objects.filter(rule='power_lost').values_list('target','state')), [('BAT0','active')])
        # Charging on AC with a healthy charge resolves both problems.
        charging={'power':{'status':'ok','collected_at':int((self.now+timedelta(seconds=60)).timestamp()),'rows':[
            {'name':'BAT0','type':'Battery','status':'Charging','percent':80},
            {'name':'ADP1','type':'Mains','status':'','online':True}]}}
        self.sample(60,modules=charging)
        self.assertEqual(list(Problem.objects.filter(rule='battery_low').values_list('target','state')), [('BAT0','resolved')])
        self.assertEqual(list(Problem.objects.filter(rule='power_lost').values_list('target','state')), [('BAT0','resolved')])
        # A re-trigger, then an unknown status: missing data never invents a zero and never resolves.
        self.sample(120,modules=discharging)
        self.sample(180,modules={'power':{'status':'ok','collected_at':int((self.now+timedelta(seconds=180)).timestamp()),'rows':[
            {'name':'BAT0','type':'Battery','status':'Unknown'},
            {'name':'ADP1','type':'Mains','status':'','online':True}]}})
        self.assertEqual(list(Problem.objects.filter(rule='battery_low',state__in=['pending','active']).values_list('target','state')), [('BAT0','active')])
        self.assertEqual(list(Problem.objects.filter(rule='power_lost',state__in=['pending','active']).values_list('target','state')), [('BAT0','active')])

    def test_docker_container_memory_rule_lifecycle(self):
        self.cfg.rules={'docker_container_memory_high':{'enabled':True,'duration':0}}
        self.cfg.save()
        rows=[{'name':'web','state':'running','health':'healthy','restarts':0,'mem_percent':95},
              {'name':'api','state':'running','health':'healthy','restarts':0,'mem_percent':50}]
        self.sample(0,modules={'docker':{'status':'ok','collected_at':int(self.now.timestamp()),'rows':rows}})
        self.assertEqual(list(Problem.objects.filter(rule='docker_container_memory_high').values_list('target','state')), [('web','active')])
        rows[0]['mem_percent']=70
        self.sample(60,modules={'docker':{'status':'ok','collected_at':int((self.now+timedelta(seconds=60)).timestamp()),'rows':rows}})
        self.assertEqual(Problem.objects.get(rule='docker_container_memory_high').state,'resolved')
        # Containers without stats produce no observation and no false recovery.
        rows=[{'name':'web','state':'running','health':'healthy','restarts':0}]
        self.sample(120,modules={'docker':{'status':'ok','collected_at':int((self.now+timedelta(seconds=120)).timestamp()),'rows':rows}})
        self.assertEqual(Problem.objects.filter(rule='docker_container_memory_high',state__in=['pending','active']).count(),0)

    def test_postgres_database_rule_lifecycle(self):
        from .alerts import evaluate_server
        self.assertIn('postgres_database_large',SERVER_RULES)
        self.cfg.rules={'postgres_database_large':{'enabled':True,'duration':0}}
        self.cfg.save()
        big={'status':'ok','reason':'','database':'ospulse','size_bytes':55*2**30,'tables':[]}
        small={'status':'ok','reason':'','database':'ospulse','size_bytes':35*2**30,'tables':[]}
        down={'status':'unavailable','reason':'query_failed','database':'','size_bytes':None,'tables':[]}
        with patch('monitor.alerts.postgres_collect',return_value=big):
            evaluate_server(self.cfg,self.now)
        problem=Problem.objects.get(rule='postgres_database_large')
        self.assertEqual((problem.host_id,problem.target,problem.state,problem.value),(None,'ospulse','active',55.0))
        self.assertTrue(Notification.objects.filter(problem=problem,kind='opened').exists())
        # Missing data never closes a problem.
        with patch('monitor.alerts.postgres_collect',return_value=down):
            evaluate_server(self.cfg,self.now+timedelta(seconds=60))
        self.assertEqual(Problem.objects.get(rule='postgres_database_large').state,'active')
        # Recovery below the threshold resolves it.
        with patch('monitor.alerts.postgres_collect',return_value=small):
            evaluate_server(self.cfg,self.now+timedelta(seconds=120))
        problem=Problem.objects.get(rule='postgres_database_large')
        self.assertEqual((problem.state,problem.threshold),('resolved',40))
        # A disabled rule cancels a live problem without a false recovery.
        with patch('monitor.alerts.postgres_collect',return_value=big):
            evaluate_server(self.cfg,self.now+timedelta(seconds=180))
        self.assertEqual(Problem.objects.filter(rule='postgres_database_large',state='active').count(),1)
        self.cfg.rules={'postgres_database_large':{'enabled':False,'duration':0}}
        self.cfg.save()
        evaluate_server(self.cfg,self.now+timedelta(seconds=240))
        self.assertEqual(Problem.objects.filter(rule='postgres_database_large',state__in=['pending','active']).count(),0)
        self.assertEqual(list(Problem.objects.filter(rule='postgres_database_large',state='cancelled').values_list('target','state')), [('ospulse','cancelled')])

    def test_all_current_rule_observations(self):
        self.host.inventory={'logical_cores':4}
        self.host.latest.update(disks=[{'mount':'/data','percent':95,'free':2**30}],interfaces=[
            {'name':'eth0','up':False,'rx':12500000,'tx':10,'errors_in':101,'errors_out':102}],
            devices={'disk:sda':{'r':2,'w':1,'rb':4096,'wb':2048},'iface:eth0':{'rx':1024,'tx':512,'err':3}},
            modules={'docker':{'status':'ok','collected_at':int(self.now.timestamp()),'rows':[{'name':'web','state':'exited','health':'unhealthy','restarts':6,'mem_percent':95}]},
                     'systemd':{'status':'ok','collected_at':int(self.now.timestamp()),'rows':[{'name':'nginx.service','active':'failed','restarts':9}]},
                     'temperatures':{'status':'ok','collected_at':int(self.now.timestamp()),'rows':[{'name':'coretemp/Package Id 0','temp':85}]},
                     'ssh':{'status':'ok','collected_at':int(self.now.timestamp()),'rows':[{'name':'ssh','failed':75}]},
                     'smart':{'status':'ok','collected_at':int(self.now.timestamp()),'rows':[
                         {'name':'sda','model':'','reallocated':3,'pending':1,'wear':8,'critical':False},
                         {'name':'nvme0n1','model':'','reallocated':None,'pending':None,'wear':None,'critical':True}]},
                     'updates':{'status':'ok','collected_at':int(self.now.timestamp()),'rows':[{'name':'updates','count':7}]},
                     'power':{'status':'ok','collected_at':int(self.now.timestamp()),'rows':[
                         {'name':'BAT0','type':'Battery','status':'Discharging','percent':15},
                         {'name':'ADP1','type':'Mains','status':'','online':False}]}})
        rows=list(observations(self.host,self.now))
        self.assertEqual({row[0] for row in rows},{key for key in SPECS if not key.startswith('website_') and key not in SERVER_RULES})
        self.assertIn(('interface_rx','eth0',100.0,self.now),rows)
        self.assertIn(('temperature_high','coretemp/Package Id 0',85,self.now),rows)
        self.assertIn(('ssh_failed_logins','ssh',75,self.now),rows)
        self.assertIn(('interface_errors','iface:eth0',3,self.now),rows)
        self.assertIn(('os_updates_available','updates',7,self.now),rows)
        self.assertIn(('battery_low','BAT0',15,self.now),rows)
        self.assertIn(('power_lost','BAT0',1,self.now),rows)
        self.assertIn(('docker_container_memory_high','web',95,self.now),rows)
        self.assertIn(('disk_reallocated','sda',3,self.now),rows)
        self.assertIn(('disk_pending','sda',1,self.now),rows)
        self.assertIn(('disk_wear_low','sda',8,self.now),rows)
        self.assertIn(('disk_smart_critical','nvme0n1',1,self.now),rows)
        for key,rule in defaults().items():
            self.assertEqual(classify(key,rule,rule['threshold']),'bad')
            self.assertEqual(classify(key,rule,rule['recovery']),'good')
            self.assertIsNone(classify(key,rule,None))
        self.assertEqual(len(validate_rules(defaults())),len(SPECS))

    def test_disabled_rules_cancel_without_false_recovery(self):
        self.sample(0);self.sample(60)
        self.cfg.rules={'cpu':{'enabled':False}}
        self.cfg.save()
        self.sample(65)
        self.assertEqual(Problem.objects.get(rule='cpu').state,'cancelled')
        self.assertFalse(Notification.objects.filter(kind='resolved').exists())

    @patch('monitor.telegram_delivery.send',return_value=('sent','',0))
    def test_delivery_order_and_encrypted_settings(self,send):
        self.sample(0);self.sample(60);self.sample(65,cpu=0)
        self.assertEqual(decrypt(self.cfg.token_encrypted),'123456:example-token-abcdefghijklmnop')
        self.assertTrue(deliver_once(self.now+timedelta(seconds=70)))
        self.assertEqual(Notification.objects.get(kind='opened').state,'sent')
        self.assertTrue(deliver_once(self.now+timedelta(seconds=80)))
        self.assertEqual(Notification.objects.get(kind='resolved').state,'sent')
        self.assertEqual(send.call_count,2)

    @patch('monitor.telegram_delivery.send',return_value=('retry','Telegram HTTP 429',60))
    def test_retry_429_and_lease(self,send):
        self.sample(0);self.sample(60)
        self.assertTrue(deliver_once(self.now+timedelta(seconds=65)))
        n=Notification.objects.get()
        self.assertEqual(n.state,'retry')
        self.assertEqual(n.attempts,1)
        self.assertIsNone(claim(timezone.now()))
        self.assertIsNotNone(claim(n.next_attempt+timedelta(seconds=1)))
        self.assertIsNone(claim(n.next_attempt+timedelta(seconds=2)))

    def test_recovery_only(self):
        self.cfg.recipients=[{**self.recipient,'opened':False}]
        self.cfg.save()
        self.sample(0);self.sample(60);self.sample(65,cpu=0)
        self.assertEqual(Notification.objects.get(kind='opened').state,'skipped')
        item=claim(self.now+timedelta(seconds=70))
        self.assertEqual(item[0].kind,'resolved')

    def test_api_security_and_validation(self):
        response=self.client.get('/api/alerts/config/')
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.json()['has_token'])
        self.assertNotIn('token_encrypted',response.json())
        self.assertNotIn('example-token',response.content.decode())
        response=self.client.put('/api/alerts/config/',{'rules':{'cpu':{'threshold':10,'recovery':20}}},content_type='application/json')
        self.assertEqual(response.status_code,400)
        self.client.force_login(get_user_model().objects.create_user('staff',is_staff=True))
        self.assertEqual(self.client.get('/api/alerts/config/').status_code,403)
        self.assertEqual(self.client.get('/api/alerts/problems/').status_code,200)
        self.assertEqual(self.client.get('/api/alerts/notifications/').status_code,403)

    def test_proxy_validation(self):
        self.assertEqual(validate_proxy('socks5h://user:pass@localhost:1080'),'socks5h://user:pass@localhost:1080')
        for proxy in ('http://localhost:80','socks5://host','socks5://host:123/path'):
            with self.assertRaises(ValueError):validate_proxy(proxy)
