from datetime import datetime, timedelta
import io
import json
from pathlib import Path
import socket
import ssl
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch

from tools import margin_observer as bot


PUBLIC = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))
URL = "http://example.com/zoo"
AGENT = b"User-Agent: MarginObserverBot/1.0 (+https://margin.v0194102-ai.xyz/bot.html)"


def reply(status=200, body=b"", headers=()):
    lines = [f"HTTP/1.1 {status} Test", f"Content-Length: {len(body)}", *headers]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + body


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.dns = self.enterContext(patch.object(bot.socket, "getaddrinfo", return_value=[PUBLIC]))
        self.socket = self.enterContext(patch.object(bot.socket, "socket"))

    def responses(self, *messages):
        sockets = []
        for message in messages:
            transport = MagicMock()
            if isinstance(message, Exception):
                stream = MagicMock()
                stream.readline.side_effect = message
                transport.makefile.return_value = stream
            else:
                transport.makefile.return_value = io.BytesIO(message)
            sockets.append(transport)
        self.socket.side_effect = sockets
        return sockets

    def assert_requests(self, resources, sockets):
        self.assertEqual(self.socket.call_count, len(resources))
        for resource, transport in zip(resources, sockets):
            transport.connect.assert_called_once_with(PUBLIC[-1])
            transport.settimeout.assert_called_once_with(15)
            transport.sendall.assert_called_once()
            request = transport.sendall.call_args.args[0].split(b"\r\n")
            self.assertEqual(request[0], f"GET {resource} HTTP/1.1".encode())
            self.assertIn(AGENT, request)
            self.assertIn(b"Host: example.com", request)
            self.assertNotIn(b"Cookie:", b"\r\n".join(request))
            self.assertNotIn(b"Authorization:", b"\r\n".join(request))

    def test_one_target_request_and_metadata_without_subresources(self):
        body = '<title>余白 &amp; Zoo</title><a href="/next">Next</a><img src="/picture">'.encode()
        transports = self.responses(reply(body=b"User-agent: *\nDisallow: /elsewhere"),
                                    reply(body=body, headers=("Content-Type: text/html; charset=UTF-8",
                                                               "Set-Cookie: secret=value")))
        record = bot.observe(URL)
        self.assert_requests(["/robots.txt", "/zoo"], transports)
        self.dns.assert_called_once_with("example.com", 80, type=socket.SOCK_STREAM)
        self.assertEqual(record["result"], "observed")
        self.assertEqual(record["title"], "余白 & Zoo")
        self.assertEqual(record["http_status"], 200)
        self.assertEqual(record["content_type"], "text/html; charset=UTF-8")
        self.assertEqual(record["bytes_received"], len(body))
        self.assertEqual(record["target_url"], URL)
        self.assertTrue(record["robots_allowed"])
        self.assertEqual(record["robots_result"], "checked")
        self.assertEqual(record["robots_http_status"], 200)
        self.assertGreaterEqual(record["elapsed_ms"], 0)
        utc = datetime.fromisoformat(record["observed_at_utc"])
        jst = datetime.fromisoformat(record["observed_at_jst"])
        self.assertEqual(utc, jst)
        self.assertEqual(utc.utcoffset(), timedelta())
        self.assertEqual(jst.utcoffset(), timedelta(hours=9))
        self.assertNotIn("secret=value", json.dumps(record))
        self.assertNotIn("/picture", json.dumps(record))

    def test_specific_groups_merge_and_longest_rule_wins(self):
        rules = b"""User-agent: MarginObserverBot
Disallow: /z
User-agent: OtherBot
Allow: /
User-agent: marginobserverbot
Allow: /zoo/open
Disallow: /zoo/*
User-agent: *
Allow: /
"""
        self.assertEqual(bot.robots_policy(rules, "/zoo/no"), (False, 0))
        self.assertEqual(bot.robots_policy(rules, "/zoo/open"), (True, 0))
        self.assertEqual(bot.robots_policy(rules, "/other"), (True, 0))
        transports = self.responses(reply(body=rules))
        record = bot.observe(URL + "/no")
        self.assert_requests(["/robots.txt"], transports)
        self.assertFalse(record["robots_allowed"])
        self.assertEqual(record["result"], "stopped")

    def test_ai2bot_allow_does_not_override_margin_observer_disallow(self):
        rules = b"User-agent: MarginObserverBot\nDisallow: /\nUser-agent: AI2Bot\nAllow: /\n"
        transports = self.responses(reply(body=rules))
        record = bot.observe(URL)
        self.assert_requests(["/robots.txt"], transports)
        self.assertFalse(record["robots_allowed"])
        self.assertEqual(record["result"], "stopped")

    def test_mj12bot_disallow_does_not_apply_to_margin_observer(self):
        rules = b"User-agent: MJ12bot\nDisallow: /\n"
        for policy in (rules, b"User-agent: MarginObserverBot\nAllow: /zoo\n" + rules):
            with self.subTest(policy=policy):
                self.socket.reset_mock()
                transports = self.responses(reply(body=policy), reply())
                record = bot.observe(URL)
                self.assert_requests(["/robots.txt", "/zoo"], transports)
                self.assertTrue(record["robots_allowed"])
                self.assertEqual(record["result"], "observed")

    def test_version_qualified_group_is_merged_with_bare_product_group(self):
        rules = (
            b"User-agent: MarginObserverBot\nDisallow: /elsewhere\n"
            b"User-agent: marginobserverbot/1.0\nDisallow: /\n"
            b"User-agent: *\nAllow: /\n"
        )
        transports = self.responses(reply(body=rules))
        record = bot.observe(URL)
        self.assert_requests(["/robots.txt"], transports)
        self.assertFalse(record["robots_allowed"])
        self.assertEqual(record["result"], "stopped")

    def test_bare_disallow_star_is_a_blanket_refusal_for_applicable_groups(self):
        for agent in (b"MarginObserverBot", b"*"):
            with self.subTest(agent=agent):
                self.socket.reset_mock()
                rules = b"User-agent: " + agent + b"\nDisallow: *\nAllow: /zoo\n"
                transports = self.responses(reply(body=rules))
                record = bot.observe(URL)
                self.assert_requests(["/robots.txt"], transports)
                self.assertFalse(record["robots_allowed"])
                self.assertEqual(record["result"], "stopped")

    def test_unknown_or_malformed_user_agent_starts_a_new_group_after_rules(self):
        for header in (b"User-agent: SomeBot/2.1", b"User-agent: Bad Bot/1.0",
                       b"User-agent:", b"User-agent BadBot", b"User-agent=BadBot"):
            with self.subTest(header=header):
                rules = (
                    b"User-agent: MarginObserverBot\nDisallow: /zoo\n"
                    + header + b"\nAllow: /zoo\n"
                    b"User-agent: *\nAllow: /\n"
                )
                self.assertFalse(bot.robots_policy(rules, "/zoo")[0])

    def test_consecutive_user_agents_share_rules_even_with_an_unmatched_name(self):
        own = b"User-agent: MarginObserverBot\n"
        malformed = b"User-agent: Bad Bot\n"
        other = b"User-agent: OtherBot\n"
        for agents in (own + malformed, malformed + own, own + other):
            with self.subTest(agents=agents):
                self.socket.reset_mock()
                transports = self.responses(reply(body=agents + b"Disallow: /\n"))
                record = bot.observe(URL)
                self.assert_requests(["/robots.txt"], transports)
                self.assertFalse(record["robots_allowed"])
                self.assertEqual(record["result"], "stopped")
        self.assertTrue(bot.robots_policy(malformed + b"Disallow: /\n", "/zoo")[0])

    def test_full_http_user_agent_is_recognized_in_robots(self):
        rules = AGENT + b"\nDisallow: /\nUser-agent: *\nAllow: /\n"
        transports = self.responses(reply(body=rules))
        record = bot.observe(URL)
        self.assert_requests(["/robots.txt"], transports)
        self.assertFalse(record["robots_allowed"])
        self.assertEqual(record["result"], "stopped")

    def test_robots_percent_escapes_anchors_queries_and_allow_ties(self):
        rules = """User-agent: *
Disallow: /動物$
Disallow: /search?secret=*
Disallow: /foo%2A
Disallow: /same
Allow: /same
""".encode()
        for target, allowed in [
            ("/%E5%8B%95%E7%89%A9", False), ("/動物/again", True),
            ("/search?%73ecret=1", False), ("/foo*", False), ("/same", True),
        ]:
            with self.subTest(target=target):
                self.assertEqual(bot.robots_policy(rules, target)[0], allowed)

    def test_dot_segments_cannot_change_checked_path(self):
        self.responses(reply(body=b"User-agent: *\nDisallow: /blocked"))
        record = bot.observe("http://example.com/public/%2e%2E/blocked")
        self.assertFalse(record["robots_allowed"])
        self.assertEqual(self.socket.call_count, 1)

    def test_missing_robots_allows_once(self):
        for status in (404, 410):
            with self.subTest(status=status):
                self.socket.reset_mock()
                transports = self.responses(reply(status), reply())
                record = bot.observe(URL)
                self.assert_requests(["/robots.txt", "/zoo"], transports)
                self.assertEqual(record["robots_result"], "missing")
                self.assertTrue(record["robots_allowed"])

    def test_robots_error_stops_before_target(self):
        for message in (
            reply(401), reply(403), reply(429), reply(503), reply(206),
            reply(body=b"\xff"),
            reply(body=b"soft error", headers=("Content-Type: text/html",)),
            ConnectionResetError(),
        ):
            with self.subTest(message=message):
                self.socket.reset_mock()
                transports = self.responses(message)
                record = bot.observe(URL)
                self.assert_requests(["/robots.txt"], transports)
                self.assertEqual(record["robots_result"], "error")
                self.assertIsNone(record["robots_allowed"])
                self.assertEqual(record["result"], "stopped")

    def test_crawl_delay_is_waited_between_requests(self):
        self.responses(reply(body=b"User-agent: *\nCrawl-delay: 1.5"), reply())
        with patch.object(bot.time, "sleep") as sleep:
            sleep.side_effect = lambda _: self.assertEqual(self.socket.call_count, 1)
            self.assertEqual(bot.observe(URL)["result"], "observed")
            sleep.assert_called_once_with(1.5)

    def test_longest_crawl_delay_can_be_exactly_sixty_seconds(self):
        rules = (
            b"User-agent: MarginObserverBot\nCrawl-delay: 15\n"
            b"User-agent: MarginObserverBot/1.0\nCrawl-delay: 60.0\n"
        )
        transports = self.responses(reply(body=rules), reply())
        with patch.object(bot.time, "sleep") as sleep:
            record = bot.observe(URL)
        sleep.assert_called_once_with(60)
        self.assert_requests(["/robots.txt", "/zoo"], transports)
        self.assertEqual(record["result"], "observed")

    def test_crawl_delay_over_sixty_stops_without_waiting_or_fetching(self):
        for delay in (b"61", b"60.000000000000000001"):
            with self.subTest(delay=delay):
                self.socket.reset_mock()
                rules = b"User-agent: *\nCrawl-delay: " + delay + b"\n"
                transports = self.responses(reply(body=rules))
                with patch.object(bot.time, "sleep") as sleep:
                    record = bot.observe(URL)
                sleep.assert_not_called()
                self.assert_requests(["/robots.txt"], transports)
                self.assertTrue(record["robots_allowed"])
                self.assertEqual(record["result"], "stopped")
                self.assertIn("Crawl-delay exceeds 60 seconds", record["reason"])

    def test_redirects_are_recorded_and_never_followed(self):
        redirect = reply(302, headers=("Location: https://other.example/moved?token=secret",))
        for messages, result in [([redirect], "stopped"), ([reply(404), redirect], "redirect")]:
            with self.subTest(result=result):
                self.socket.reset_mock()
                self.responses(*messages)
                record = bot.observe(URL)
                self.assertEqual(record["result"], result)
                self.assertEqual(record["redirect_location"], "https://other.example/moved")
                self.assertEqual(self.socket.call_count, len(messages))

    def test_target_errors_and_timeout_are_not_retried(self):
        for message, status in [(reply(429), 429), (reply(403), 403), (reply(503), 503),
                                (TimeoutError(), None)]:
            with self.subTest(status=status):
                self.socket.reset_mock()
                transports = self.responses(reply(404), message)
                record = bot.observe(URL)
                self.assert_requests(["/robots.txt", "/zoo"], transports)
                self.assertEqual(record["http_status"], status)
                self.assertEqual(record["result"], "stopped")
                self.assertIsNotNone(record["elapsed_ms"])
                if status is None:
                    self.assertIn("timed out", record["reason"])

    def test_private_and_special_dns_answers_prevent_any_connection(self):
        for ip in ("127.0.0.1", "192.168.0.1", "169.254.169.254", "100.64.0.1", "224.0.0.1",
                   "::1", "fe80::1", "fd00::1", "::ffff:127.0.0.1"):
            with self.subTest(ip=ip):
                family = socket.AF_INET6 if ":" in ip else socket.AF_INET
                sockaddr = (ip, 80, 0, 0) if family == socket.AF_INET6 else (ip, 80)
                self.dns.return_value = [PUBLIC, (family, socket.SOCK_STREAM, 6, "", sockaddr)]
                self.assertEqual(bot.observe(URL)["result"], "stopped")
                self.socket.assert_not_called()

    def test_invalid_urls_are_rejected_before_dns(self):
        for url in ("file:///tmp/example", "http://localhost/", "http://my.local/", "http://a:0/",
                    "http://user:secret@example.com/", "http://a/\nignored", "http://a/%XX"):
            with self.subTest(url=url):
                record = bot.observe(url)
                self.assertEqual(record["result"], "stopped")
                self.assertNotIn("secret", json.dumps(record))
                self.dns.assert_not_called()
                self.socket.assert_not_called()

    def test_tls_uses_verified_context_and_original_hostname(self):
        self.dns.return_value = [(*PUBLIC[:-1], ("93.184.216.34", 443))]
        transports = self.responses(reply(404), reply())
        context = ssl.create_default_context()
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        with patch.object(bot.ssl, "create_default_context", return_value=context) as factory, \
                patch.object(context, "wrap_socket", side_effect=lambda sock, **_: sock) as wrap:
            record = bot.observe("https://example.com/zoo")
        self.assertEqual(record["result"], "observed")
        self.assertEqual(factory.call_count, 2)
        self.assertEqual(wrap.call_count, 2)
        for transport, call in zip(transports, wrap.call_args_list):
            self.assertEqual(call.args, (transport,))
            self.assertEqual(call.kwargs, {"server_hostname": "example.com"})

    def test_size_limit_handles_known_and_unknown_lengths(self):
        oversized = b"x" * (bot.MAX_BODY + 8)
        for response, size in [
            (reply(body=oversized), 0),
            (b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + oversized, bot.MAX_BODY),
        ]:
            with self.subTest(size=size):
                self.socket.reset_mock()
                self.responses(reply(404), response)
                record = bot.observe(URL)
                self.assertEqual(record["result"], "stopped")
                self.assertIn("1 MiB", record["reason"])
                self.assertEqual(record["bytes_received"], size)
                self.assertEqual(record["http_status"], 200)

    def test_truncated_robots_is_never_used_as_a_complete_policy(self):
        response = b"HTTP/1.1 200 OK\r\nContent-Length: 1024\r\n\r\nUser-agent: *\n"
        transports = self.responses(response)
        record = bot.observe(URL)
        self.assertEqual(record["robots_result"], "error")
        self.assertIsNone(record["robots_allowed"])
        self.assert_requests(["/robots.txt"], transports)

    def test_robots_as_target_uses_the_existing_response(self):
        rules = b"User-agent: *\nDisallow: /"
        transports = self.responses(reply(body=rules))
        record = bot.observe("http://example.com/robots.txt")
        self.assert_requests(["/robots.txt"], transports)
        self.assertEqual(record["result"], "observed")
        self.assertEqual(record["bytes_received"], len(rules))

    def test_console_and_opt_in_json_lines_log(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / ".observations" / "observations.jsonl"
            with patch.object(bot, "LOG_FILE", log):
                for args in ([URL], ["--log", URL], ["--log", URL]):
                    self.responses(reply(404), reply())
                    console = io.StringIO()
                    with patch("sys.argv", ["margin_observer.py", *args]), redirect_stdout(console):
                        self.assertEqual(bot.main(), 0)
                    if args == [URL]:
                        self.assertFalse(log.exists())
                    else:
                        lines = log.read_text(encoding="utf-8").splitlines()
                        self.assertEqual(json.loads(lines[-1]), json.loads(console.getvalue()))
                self.assertEqual(len(lines), 2)


if __name__ == "__main__":
    unittest.main()
