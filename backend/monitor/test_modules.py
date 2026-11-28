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
                      {'docker':{'status':'ok','collected_at':1790000000,'rows':[{'name':'x'}]*49}}):
            self.assertEqual(self.ingest(modules=value).status_code,400)
        self.assertEqual(Sample.objects.count(),0)
