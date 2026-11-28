import unittest
from unittest.mock import patch, MagicMock
from ospulse_agent import validate_config, upload, NoRedirect


class AgentTests(unittest.TestCase):
    def test_legacy_config(self):
        self.assertEqual(validate_config(dict(url="https://example.com/", token="abc")),
                         dict(url="https://example.com", token="abc", interval=5))

    def test_invalid(self):
        for config in (dict(url="http://example.com", token="abc"),
                       dict(url="https://user@example.com", token="abc"),
                       dict(url="https://example.com/path", token="abc"),
                       dict(url="https://example.com", token="a\nb"),
                       dict(url="https://example.com", token="abc", interval=16),
                       dict(url="https://example.com", token="abc", interval=True)):
            with self.subTest(config=config), self.assertRaises(ValueError):
                validate_config(config)

    def test_no_redirect(self):
        self.assertIsNone(NoRedirect().redirect_request(None,None,302,"",{}, "https://other.example"))

    @patch("ospulse_agent.urllib.request.build_opener")
    def test_upload(self, builder):
        response = builder.return_value.open.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b'{"ok": true}'
        upload(dict(url="https://example.com", token="abc"), {"cpu": 1})
        request = builder.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url,"https://example.com/api/ingest/")
        self.assertEqual(request.get_header("Authorization"),"Bearer abc")


if __name__ == "__main__":
    unittest.main()
