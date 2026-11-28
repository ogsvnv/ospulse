import hashlib
from django.test import TestCase
from django.contrib.auth import get_user_model
from .models import Host,Sample
class ApiTests(TestCase):
    def setUp(self):
        self.host=Host.objects.create(name='test',token_hash=hashlib.sha256(b'test-token').hexdigest())
        self.metrics=dict(cpu=10,ram=20,swap=0,disk=30,rx=0,tx=0,uptime=100,load=0.1)
    def test_ingest(self):
        self.assertEqual(self.client.post('/api/ingest/',self.metrics,content_type='application/json').status_code,401)
        self.assertEqual(self.client.post('/api/ingest/',self.metrics,content_type='application/json',HTTP_AUTHORIZATION='Bearer test-token').status_code,200)
        self.assertEqual(Sample.objects.count(),1)
        self.assertEqual(self.client.post('/api/ingest/',{**self.metrics,'cpu':101},content_type='application/json',HTTP_AUTHORIZATION='Bearer test-token').status_code,400)
    def test_private_dashboard(self):
        self.assertEqual(self.client.get('/api/hosts/').status_code,403)
        u=get_user_model().objects.create_user('admin',is_staff=True)
        self.client.force_login(u)
        self.assertEqual(self.client.get('/api/hosts/').status_code,200)
