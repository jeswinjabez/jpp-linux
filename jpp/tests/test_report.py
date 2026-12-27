import unittest

import helpers  # noqa: F401
from jpp.report import redact


class Redact(unittest.TestCase):
    def test_secrets_go(self):
        for text, secret in [
                ("password=hunter22", "hunter22"), ("DB_PASSWORD='two words'", "two words"),
                ('{"token": "abc123def"}', "abc123def"), ("mysqldump --password hunter22 shop", "hunter22"),
                ("postgres://shop:hunter22@db:5432/shop", "hunter22"), ("requirepass hunter22", "hunter22"),
                ("Authorization: Bearer abcdefghijkl", "abcdefghijkl"), ("Authorization: Basic aGVsbG86eA==", "aGVsbG86eA"),
                ("api_key = 0123456789", "0123456789"), ("AWS_SECRET_ACCESS_KEY=wJalrXUtn", "wJalrXUtn"),
                ("CREATE USER x IDENTIFIED BY 'hunter22'", "hunter22"),
                ("jo:$6$saltsalt$0123456789abcdef:19000", "0123456789abcdef"),
                ("-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNza\n-----END OPENSSH PRIVATE KEY-----", "b3BlbnNza"),
                ("-----BEGIN PRIVATE KEY-----\ncut off b3BlbnNza", "b3BlbnNza"),
                ("ghp_0123456789abcdefghijABCDEFGHIJ", "0123456789abcdefghij")]:
            self.assertNotIn(secret, redact(text), text)
            self.assertIn("removed]", redact(text), text)

    def test_logs_stay_readable(self):
        for text in ["nginx: [emerg] bind() to 0.0.0.0:80 failed (98: Address already in use)",
                     "Failed password for jo from 10.0.0.2 port 51234 ssh2", "tcp LISTEN 0 511 0.0.0.0:80",
                     "pam_unix(sudo:auth): authentication failure", "https://example.com:8080/path"]:
            self.assertEqual(redact(text), text)


if __name__ == "__main__":
    unittest.main()
