import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from jobhunt.http import Http, HttpError

UA = "jobhunt-test/1.0"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        srv = self.server
        with srv.lock:
            srv.hits.append((self.path, time.monotonic()))
            srv.user_agents.append(self.headers.get("User-Agent"))
        if self.path == "/json":
            self._send(200, b'{"ok": true}', "application/json")
        elif self.path == "/text":
            self._send(200, "привет".encode("utf-8"), "text/plain; charset=utf-8")
        elif self.path == "/truncated":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "100")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"short")
            self.close_connection = True
        elif self.path in ("/404", "/410", "/429", "/408"):
            self._send(int(self.path[1:]), b"no", "text/plain")
        elif self.path == "/bad":
            self._send(200, b"<html>not json</html>", "text/html")
        else:
            self._send(500, b"boom", "text/plain")

    def _send(self, status, body, ctype):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.server.lock = threading.Lock()
        cls.server.hits = []
        cls.server.user_agents = []
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        with self.server.lock:
            self.server.hits.clear()
            self.server.user_agents.clear()

    def hits(self, path):
        with self.server.lock:
            return [t for p, t in self.server.hits if p == path]

    def make(self, **kw):
        return Http(UA, min_interval=kw.pop("min_interval", 0), retry_delay=0, **kw)

    def test_get_json_ok(self):
        self.assertEqual(self.make().get_json(self.base + "/json"), {"ok": True})

    def test_get_text_ok(self):
        self.assertEqual(self.make().get_text(self.base + "/text"), "привет")

    def test_status_500_raises_after_three_attempts(self):
        with self.assertRaises(HttpError):
            self.make().get_text(self.base + "/fail")
        self.assertEqual(len(self.hits("/fail")), 3)

    def test_status_404_is_not_retried(self):
        for status in ("404", "410"):
            with self.subTest(status=status), self.assertRaises(HttpError) as cm:
                self.make().get_text(self.base + "/" + status)
            self.assertEqual(len(self.hits("/" + status)), 1)
            self.assertIn(status, str(cm.exception))

    def test_not_retried_status_is_kept_on_the_error(self):
        with self.assertRaises(HttpError) as cm:
            self.make().get_json(self.base + "/404")
        self.assertEqual(cm.exception.status, 404)

    def test_network_error_has_no_status(self):
        with self.assertRaises(HttpError) as cm:
            self.make().get_text("http://127.0.0.1:1/")
        self.assertIsNone(cm.exception.status)

    def test_status_429_and_408_are_retried(self):
        for status in ("429", "408"):
            with self.subTest(status=status), self.assertRaises(HttpError):
                self.make().get_text(self.base + "/" + status)
            self.assertEqual(len(self.hits("/" + status)), 3)

    def test_invalid_json_raises_http_error(self):
        with self.assertRaises(HttpError):
            self.make().get_json(self.base + "/bad")
        self.assertEqual(len(self.hits("/bad")), 3)

    def test_network_error_raises_http_error(self):
        # Port 1 on loopback is closed: connection refused.
        with self.assertRaises(HttpError):
            self.make().get_text("http://127.0.0.1:1/")

    def test_truncated_body_raises_http_error_after_three_attempts(self):
        with self.assertRaises(HttpError):
            self.make().get_text(self.base + "/truncated")
        self.assertEqual(len(self.hits("/truncated")), 3)

    def test_user_agent_is_sent(self):
        self.make().get_text(self.base + "/text")
        self.assertEqual(self.server.user_agents, [UA])

    def test_min_interval_between_requests_to_same_host(self):
        http = self.make(min_interval=0.2)
        http.get_text(self.base + "/text")
        http.get_text(self.base + "/text")
        first, second = self.hits("/text")
        self.assertGreaterEqual(second - first, 0.2 - 0.02)

    def test_min_interval_holds_between_threads(self):
        http = self.make(min_interval=0.1)
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(http.get_text, [self.base + "/text"] * 4))
        hits = sorted(self.hits("/text"))
        self.assertEqual(len(hits), 4)
        for earlier, later in zip(hits, hits[1:]):
            self.assertGreaterEqual(later - earlier, 0.1 - 0.03)


if __name__ == "__main__":
    unittest.main()
