import hashlib
from django.contrib.auth import get_user_model
from django.test import TestCase
from .models import Host,Sample


class ModulesTests(TestCase):
    def setUp(self):
        self.host=Host.objects.create(name='test',token_hash=hashlib.sha256(b'test').hexdigest())
        self.client.force_login(get_user_model().objects.create_user('staff',is_staff=True))
        self.base=dict(cpu=1,ram=2,swap=0,disk=3,rx=4,tx=5,uptime=100,load=.1)

    def ingest(self,**extra):
        return self.client.post('/api/ingest/',{**self.base,**extra},content_type='application/json',HTTP_AUTHORIZATION='Bearer test')

    def test_modules_current_only_and_legacy(self):
        payload={'docker':{'status':'ok','collected_at':1790000000,'rows':[{'name':'web','state':'running','restarts':0,'environment':'secret'}]},
                 'systemd':{'status':'unavailable','collected_at':1790000000,'reason':'systemctl_unavailable','rows':[]}}
        self.assertEqual(self.ingest(modules=payload).status_code,200)
        data=self.client.get(f'/api/hosts/{self.host.pk}/').json()['metrics']['modules']
        self.assertEqual(data['docker']['rows'][0]['restarts'],0)
        self.assertNotIn('environment',data['docker']['rows'][0])
        self.assertEqual(data['systemd']['status'],'unavailable')
        self.assertNotIn('modules',Sample.objects.first().metrics)
        self.assertEqual(self.ingest().status_code,200)
        self.host.refresh_from_db()
        self.assertNotIn('modules',self.host.latest)

    def test_invalid_module(self):
        for value in ([], {'docker':{'status':'ok','collected_at':True}},
                      {'docker':{'status':'ok','collected_at':1790000000,'rows':[{'name':'x'}]*257}}):
            self.assertEqual(self.ingest(modules=value).status_code,400)
        self.assertEqual(Sample.objects.count(),0)


    def test_temperatures_module_rows_are_cleaned_and_bounded(self):
        payload={'temperatures':{'status':'ok','collected_at':1790000000,'rows':[
            {'name':'coretemp/Package Id 0','temp':45.5,'voltage':'secret'},
            {'name':'nvme/temp1','temp':-5.0}]}}
        self.assertEqual(self.ingest(modules=payload).status_code,200)
        data=self.client.get(f'/api/hosts/{self.host.pk}/').json()['metrics']['modules']['temperatures']
        self.assertEqual(data['rows'][0],{'name':'coretemp/Package Id 0','temp':45.5})
        self.assertEqual(data['rows'][1]['temp'],-5.0)
        self.assertNotIn('modules',Sample.objects.first().metrics)
        for invalid in ({'name':'x','temp':200},{'name':'x','temp':-60},{'name':'x','temp':True},{'name':'x','temp':'45'}):
            value={'temperatures':{'status':'ok','collected_at':1790000000,'rows':[invalid]}}
            self.assertEqual(self.ingest(modules=value).status_code,400)
        rows=[{'name':f'sensor{i}','temp':50} for i in range(33)]
        self.assertEqual(self.ingest(modules={'temperatures':{'status':'ok','collected_at':1790000000,'rows':rows}}).status_code,400)

    def test_ssh_module_counter_is_cleaned_and_bounded(self):
        payload={'ssh':{'status':'ok','collected_at':1790000000,'rows':[{'name':'ssh','failed':42,'logs':'never'}]}}
        self.assertEqual(self.ingest(modules=payload).status_code,200)
        data=self.client.get(f'/api/hosts/{self.host.pk}/').json()['metrics']['modules']['ssh']
        self.assertEqual(data['rows'],[{'name':'ssh','failed':42}])
        for invalid in ({'name':'ssh','failed':True},{'name':'ssh','failed':-1},{'name':'ssh','failed':'42'}):
            value={'ssh':{'status':'ok','collected_at':1790000000,'rows':[invalid]}}
            self.assertEqual(self.ingest(modules=value).status_code,400)
        rows=[{'name':f'ssh{i}','failed':1} for i in range(5)]
        self.assertEqual(self.ingest(modules={'ssh':{'status':'ok','collected_at':1790000000,'rows':rows}}).status_code,400)

    def test_smart_module_rows_are_cleaned_and_bounded(self):
        payload={'smart':{'status':'ok','collected_at':1790000000,'rows':[
            {'name':'sda','model':'Samsung SSD 860','reallocated':4,'pending':None,'wear':92,'critical':False,'serial':'never'}]}}
        self.assertEqual(self.ingest(modules=payload).status_code,200)
        data=self.client.get(f'/api/hosts/{self.host.pk}/').json()['metrics']['modules']['smart']
        self.assertEqual(data['rows'],[{'name':'sda','model':'Samsung SSD 860','reallocated':4,'pending':None,'wear':92,'critical':False}])
        for invalid in ({'name':'sda','wear':101},{'name':'sda','critical':'yes'},{'name':'sda','reallocated':-1}):
            value={'smart':{'status':'ok','collected_at':1790000000,'rows':[invalid]}}
            self.assertEqual(self.ingest(modules=value).status_code,400)
        rows=[{'name':f'sd{chr(97+i)}'} for i in range(17)]
        self.assertEqual(self.ingest(modules={'smart':{'status':'ok','collected_at':1790000000,'rows':rows}}).status_code,400)

    def test_updates_module_counter_is_cleaned_and_bounded(self):
        payload={'updates':{'status':'ok','collected_at':1790000000,'rows':[{'name':'updates','count':7,'packages':'never'}]}}
        self.assertEqual(self.ingest(modules=payload).status_code,200)
        data=self.client.get(f'/api/hosts/{self.host.pk}/').json()['metrics']['modules']['updates']
        self.assertEqual(data['rows'],[{'name':'updates','count':7}])
        # Zero updates is a valid state; missing/invalid data must not become zero.
        self.assertEqual(self.ingest(modules={'updates':{'status':'ok','collected_at':1790000000,'rows':[{'name':'updates','count':0}]}}).status_code,200)
        for invalid in ({'name':'updates','count':True},{'name':'updates','count':-1},{'name':'updates','count':'7'},{'name':'updates','count':10**7}):
            value={'updates':{'status':'ok','collected_at':1790000000,'rows':[invalid]}}
            self.assertEqual(self.ingest(modules=value).status_code,400)
        rows=[{'name':f'updates{i}','count':1} for i in range(2)]
        self.assertEqual(self.ingest(modules={'updates':{'status':'ok','collected_at':1790000000,'rows':rows}}).status_code,400)

    def test_power_module_rows_are_cleaned_and_bounded(self):
        payload={'power':{'status':'ok','collected_at':1790000000,'rows':[
            {'name':'BAT0','type':'Battery','status':'Discharging','percent':42,'serial':'never'},
            {'name':'ADP1','type':'Mains','status':'','online':False}]}}
        self.assertEqual(self.ingest(modules=payload).status_code,200)
        data=self.client.get(f'/api/hosts/{self.host.pk}/').json()['metrics']['modules']['power']
        self.assertEqual(data['rows'][0],{'name':'BAT0','type':'Battery','status':'Discharging','percent':42})
        self.assertEqual(data['rows'][1],{'name':'ADP1','type':'Mains','status':'','online':False})
        self.assertNotIn('modules',Sample.objects.first().metrics)
        for invalid in ({'name':'BAT0','type':'Battery','status':'Discharging','percent':101},
                        {'name':'BAT0','type':'Battery','status':'Discharging','percent':-1},
                        {'name':'BAT0','type':'Battery','status':'Discharging','percent':'42'},
                        {'name':'ADP1','type':'Mains','status':'','online':'yes'}):
            value={'power':{'status':'ok','collected_at':1790000000,'rows':[invalid]}}
            self.assertEqual(self.ingest(modules=value).status_code,400)
        rows=[{'name':f'SUP{i}','type':'USB','status':''} for i in range(9)]
        self.assertEqual(self.ingest(modules={'power':{'status':'ok','collected_at':1790000000,'rows':rows}}).status_code,400)

    def test_docker_stats_fields_are_cleaned_and_bounded(self):
        payload={'docker':{'status':'ok','collected_at':1790000000,'rows':[
            {'name':'web','state':'running','restarts':0,'cpu_percent':12.5,'mem_usage_bytes':2**20,
             'mem_limit_bytes':2**30,'mem_percent':42.5,'secret':'never'}]}}
        self.assertEqual(self.ingest(modules=payload).status_code,200)
        data=self.client.get(f'/api/hosts/{self.host.pk}/').json()['metrics']['modules']['docker']
        self.assertEqual(data['rows'][0]['cpu_percent'],12.5)
        self.assertEqual(data['rows'][0]['mem_usage_bytes'],2**20)
        self.assertEqual(data['rows'][0]['mem_percent'],42.5)
        self.assertNotIn('secret',data['rows'][0])
        for invalid in ({'name':'web','cpu_percent':-1},{'name':'web','cpu_percent':10**6+1},
                        {'name':'web','mem_percent':101},{'name':'web','mem_usage_bytes':'x'},
                        {'name':'web','mem_limit_bytes':2**50+1}):
            value={'docker':{'status':'ok','collected_at':1790000000,'rows':[invalid]}}
            self.assertEqual(self.ingest(modules=value).status_code,400)

    def test_dockers_endpoint_returns_latest_inventory_by_host(self):
        payload = {'docker': {'status': 'ok', 'collected_at': 1790000000,
                              'rows': [{'id': 'abc123', 'name': 'web',
                                        'image': 'nginx:1.29', 'state': 'running'}]}}
        self.assertEqual(self.ingest(modules=payload).status_code, 200)
        response = self.client.get('/api/dockers/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]['name'], 'test')
        self.assertEqual(response.json()[0]['docker']['rows'][0]['name'], 'web')
