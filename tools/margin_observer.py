"""Observe one public web page after checking its origin's robots.txt."""

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email.message import Message
from html.parser import HTMLParser
import http.client
import ipaddress
import json
from pathlib import Path
import re
import socket
import ssl
import string
import time
from urllib.parse import quote, urlsplit


BOT_NAME = "MarginObserverBot"
USER_AGENT = f"{BOT_NAME}/1.0 (+https://margin.v0194102-ai.xyz/bot.html)"
TIMEOUT = 15
MAX_CRAWL_DELAY = 60
MAX_BODY = 1024 * 1024
LOG_FILE = Path(__file__).resolve().parents[1] / ".observations" / "observations.jsonl"
UNRESERVED = string.ascii_letters + string.digits + "-._~"
URL_SAFE = "/:@!$&'()*+,;=?%"
REDIRECTS = {300, 301, 302, 303, 305, 307, 308}
NETWORK_ERRORS = (OSError, http.client.HTTPException)


class ObservationError(Exception):
    pass


def safe_url(value):
    """Keep URL metadata without credentials, query values or fragments."""
    if not value:
        return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    authority = parts.netloc.rsplit("@", 1)[-1]
    if parts.scheme and not authority:
        return None
    return parts._replace(netloc=authority, query="", fragment="").geturl()


def normalize_escapes(value):
    def normalize(match):
        token = chr(int(match[0][1:], 16))
        return token if token in UNRESERVED else match[0].upper()

    return re.sub(r"%[0-9a-fA-F]{2}", normalize, value)


def normalize_path(path):
    # Send the same dot-segment-normalized path that is checked against robots.txt.
    path = normalize_escapes(path)
    segments = []
    for segment in path.split("/")[1:]:
        if segment == "..":
            if segments:
                segments.pop()
        elif segment != ".":
            segments.append(segment)
    if path.endswith(("/.", "/..")):
        segments.append("")
    return "/" + "/".join(segments)


@dataclass(frozen=True)
class Target:
    scheme: str
    host: str
    port: int
    resource: str


def validate_url(url):
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url):
        raise ObservationError("URL contains a space or control character")
    if "\\" in url or re.search(r"%(?![0-9a-fA-F]{2})", url):
        raise ObservationError("URL contains a backslash or invalid percent escape")
    try:
        parts = urlsplit(url)
        hostname = parts.hostname
        port = parts.port
        if parts.scheme not in {"http", "https"} or not hostname:
            raise ObservationError("A public HTTP or HTTPS URL is required")
        if "@" in parts.netloc or "%" in hostname:
            raise ObservationError("URL credentials and scoped addresses are forbidden")
        if port == 0 or parts.netloc.endswith(":"):
            raise ObservationError("Invalid URL port")
        host = hostname.encode("idna").decode("ascii")
        if not re.fullmatch(r"[a-zA-Z0-9.:-]+", host):
            raise ObservationError("Invalid URL hostname")
    except (ValueError, UnicodeError):
        raise ObservationError("Invalid URL") from None
    if host.rstrip(".").lower().split(".")[-1] in {"localhost", "local"}:
        raise ObservationError("Local hostnames are forbidden")
    path = normalize_path(parts.path or "/")
    resource = quote(path, safe=URL_SAFE)
    if "?" in url.split("#", 1)[0]:
        resource += "?" + quote(parts.query, safe=URL_SAFE)
    return Target(parts.scheme, host, port or (443 if parts.scheme == "https" else 80), resource)


def resolve_public(host, port):
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not addresses:
        raise ObservationError("DNS returned no addresses")
    for family, _, _, _, sockaddr in addresses:
        address = ipaddress.ip_address(sockaddr[0])
        if (
            family not in {socket.AF_INET, socket.AF_INET6}
            or not address.is_global
            or address.is_multicast
            or address.is_reserved
        ):
            raise ObservationError("DNS or URL points to a non-public address")
        if isinstance(address, ipaddress.IPv6Address) and (
            address.is_site_local or address.ipv4_mapped or address.sixtofour
            or address.teredo or sockaddr[3]
        ):
            raise ObservationError("Scoped or IPv4-embedded IPv6 addresses are forbidden")
    return addresses[0]


class PublicConnection(http.client.HTTPConnection):
    def __init__(self, target, address):
        default_port = 443 if target.scheme == "https" else 80
        self.default_port = default_port
        super().__init__(target.host, target.port, timeout=TIMEOUT)
        self.address = address
        self.use_tls = target.scheme == "https"

    def connect(self):
        family, kind, proto, _, sockaddr = self.address
        # Connect to the validated DNS result. Keep the original host for Host and TLS.
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(self.timeout)
            sock.connect(sockaddr)
            if self.use_tls:
                sock = ssl.create_default_context().wrap_socket(
                    sock, server_hostname=self.host.rstrip(".")
                )
        except BaseException:
            sock.close()
            raise
        self.sock = sock


@dataclass
class Response:
    status: int
    elapsed_ms: int = 0
    content_type: str | None = None
    location: str | None = None
    encoding: str = "identity"
    body: bytearray = field(default_factory=bytearray)
    error: str | None = None


def error_label(error):
    if isinstance(error, TimeoutError):
        return "request timed out"
    if isinstance(error, ssl.SSLCertVerificationError):
        return "TLS certificate verification failed"
    if isinstance(error, socket.gaierror):
        return "DNS resolution failed"
    return type(error).__name__


def read_body(raw, response, deadline):
    if raw.length is not None and raw.length > MAX_BODY:
        response.error = "response exceeds 1 MiB"
        return
    while len(response.body) < MAX_BODY:
        if time.monotonic() >= deadline:
            raise TimeoutError
        remaining = MAX_BODY - len(response.body)
        chunk = raw.read1(min(remaining, 65536))
        if not chunk:
            if raw.length:
                response.error = "response ended before Content-Length"
            return
        response.body.extend(chunk)
    if raw.length != 0:
        response.error = "response reached the 1 MiB limit before EOF"


def fetch(target, address, resource):
    start = time.monotonic()
    connection = PublicConnection(target, address)
    try:
        connection.request("GET", resource, headers={
            "User-Agent": USER_AGENT,
            "Accept-Encoding": "identity",
            "Connection": "close",
        })
        with connection.getresponse() as raw:
            response = Response(
                raw.status, content_type=raw.getheader("Content-Type"),
                location=raw.getheader("Location"),
                encoding=raw.getheader("Content-Encoding", "identity").strip().lower(),
            )
            # Error and redirect metadata are sufficient. Skip their response bodies.
            if 200 <= raw.status < 300:
                try:
                    read_body(raw, response, start + TIMEOUT)
                except NETWORK_ERRORS as error:
                    response.error = error_label(error)
            response.elapsed_ms = round((time.monotonic() - start) * 1000)
            return response
    finally:
        connection.close()


def comparison_text(value):
    return normalize_escapes(quote(value, safe=URL_SAFE.replace("*", "").replace("$", "")))


def rule_matches(parts, anchored, resource):
    if not resource.startswith(parts[0]):
        return False
    start = len(parts[0])
    if len(parts) == 1:
        return not anchored or start == len(resource)
    end = len(resource)
    if anchored:
        if not resource.endswith(parts[-1]):
            return False
        end -= len(parts[-1])
        parts = parts[:-1]
    for part in parts[1:]:
        position = resource.find(part, start, end)
        if position < 0:
            return False
        start = position + len(part)
    return start <= end


def robots_agent(value):
    # RFC 9309 product tokens consist of letters, "_" and "-", with "*" as the fallback.
    if re.fullmatch(r"[a-zA-Z_-]+|\*", value):
        return value.lower()
    # Compatibility: recognize our full HTTP User-Agent when copied into robots.txt.
    if value.lower() == USER_AGENT.lower():
        return BOT_NAME.lower()
    # Also accept digits and an optional /version suffix in product names.
    match = re.fullmatch(r"([a-zA-Z0-9_-]+)(?:/[a-zA-Z0-9._+-]+)?", value)
    return match[1].lower() if match else None


def robots_groups(text):
    agents, rules, delays = [], [], []
    for line in text.split("\n"):
        line = line.partition("#")[0].strip()
        key, separator, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent" or re.match(r"^user-agent[\s=]", key):
            agent = robots_agent(value) if key == "user-agent" and separator else None
            # RFC 9309 groups share consecutive User-agent lines before their rules.
            # Keep malformed values in that sequence as names that cannot match.
            if agents and (rules or delays):
                yield agents, rules, delays
                agents, rules, delays = [], [], []
            agents.append(agent)
        elif separator and agents and key in {"allow", "disallow"}:
            rules.append((key == "allow", value))
        elif separator and agents and key == "crawl-delay":
            delays.append(value)
    if agents:
        yield agents, rules, delays


def robots_policy(body, resource):
    groups = list(robots_groups(body.decode("utf-8-sig")))
    product = BOT_NAME.lower()
    if not any(product in agents for agents, _, _ in groups):
        product = "*"
    path = comparison_text(resource)
    best = (-1, True)
    deny_all = False
    delay = Decimal(0)
    for agents, rules, delays in groups:
        if product not in agents:
            continue
        for allowed, pattern in rules:
            # Compatibility: a bare Disallow: * expresses a blanket refusal.
            if not allowed and pattern == "*":
                deny_all = True
            if not pattern.startswith("/"):
                continue
            anchored = pattern.endswith("$")
            parts = [comparison_text(part) for part in pattern.removesuffix("$").split("*")]
            if rule_matches(parts, anchored, path):
                specificity = sum(map(len, parts)) + len(parts) - 1 + anchored
                best = max(best, (specificity, allowed))
        for value in delays:
            if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
                raise ObservationError("Invalid Crawl-delay")
            delay = max(delay, Decimal(value))
    return (best[1] and not deny_all) or resource == "/robots.txt", delay


class TitleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_title = False
        self.complete = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "title" and not self.complete:
            self.in_title = True

    def handle_endtag(self, tag):
        if tag == "title" and self.in_title:
            self.in_title = False
            self.complete = True

    def handle_data(self, data):
        if self.in_title:
            self.parts.append(data)


def page_title(response):
    media_type = Message()
    media_type["Content-Type"] = response.content_type or "application/octet-stream"
    if response.encoding != "identity" or media_type.get_content_type() not in {
        "text/html", "application/xhtml+xml",
    }:
        return None
    charset = media_type.get_content_charset() or "utf-8-sig"
    try:
        text = response.body.decode(charset, errors="replace")
    except (LookupError, TypeError, ValueError):
        text = response.body.decode("utf-8-sig", errors="replace")
    parser = TitleParser()
    try:
        parser.feed(text)
        parser.close()
    except ValueError:
        return None
    if parser.complete:
        return " ".join("".join(parser.parts).split())[:512] or None
    return None


def observe(url):
    now = datetime.now(timezone.utc)
    record = {
        "observed_at_utc": now.isoformat(),
        "observed_at_jst": now.astimezone(timezone(timedelta(hours=9))).isoformat(),
        "target_url": safe_url(url),
        "user_agent": USER_AGENT,
        "robots_result": "not_requested",
        "robots_http_status": None,
        "robots_allowed": None,
        "http_status": None,
        "content_type": None,
        "bytes_received": 0,
        "elapsed_ms": None,
        "title": None,
        "redirect_location": None,
        "result": "stopped",
        "reason": None,
    }
    try:
        target = validate_url(url)
        address = resolve_public(target.host, target.port)
        record["robots_result"] = "error"
        robots = fetch(target, address, "/robots.txt")
        record["robots_http_status"] = robots.status
        delay = Decimal(0)
        if robots.status in {404, 410}:
            record.update(robots_result="missing", robots_allowed=True)
        elif robots.status in REDIRECTS:
            record.update(robots_result="redirect", redirect_location=safe_url(robots.location or ""))
            raise ObservationError("robots.txt redirected")
        elif robots.status not in {200, 204} or robots.error:
            raise ObservationError(robots.error or f"robots.txt returned HTTP {robots.status}")
        elif robots.encoding != "identity" or (
            (robots.content_type or "").split(";", 1)[0].strip().lower() == "text/html"
        ):
            raise ObservationError("robots.txt returned encoded content or HTML")
        else:
            allowed, delay = robots_policy(robots.body, target.resource)
            record.update(robots_result="checked", robots_allowed=allowed)
            if not allowed:
                raise ObservationError("robots.txt disallows this URL")
            if delay > MAX_CRAWL_DELAY:
                raise ObservationError(f"Crawl-delay exceeds {MAX_CRAWL_DELAY} seconds")

        if target.resource == "/robots.txt":
            response = robots
        else:
            robots.body.clear()
            if delay:
                time.sleep(float(delay))
            started = time.monotonic()
            try:
                response = fetch(target, address, target.resource)
            finally:
                record["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        record.update(
            http_status=response.status, content_type=response.content_type,
            bytes_received=len(response.body), elapsed_ms=response.elapsed_ms,
        )
        if response.status in REDIRECTS:
            record.update(result="redirect", redirect_location=safe_url(response.location or ""),
                          reason="Target page redirected")
        elif response.error:
            raise ObservationError(response.error)
        elif not 200 <= response.status < 300:
            raise ObservationError(f"Target page returned HTTP {response.status}")
        else:
            record.update(result="observed", title=page_title(response))
    except (ObservationError, UnicodeError, KeyboardInterrupt, OSError, http.client.HTTPException) as error:
        if isinstance(error, ObservationError):
            record["reason"] = str(error)
        elif isinstance(error, UnicodeError):
            record["reason"] = "Invalid Unicode in URL or robots.txt"
        elif isinstance(error, KeyboardInterrupt):
            record["reason"] = "Interrupted by operator"
        else:
            record["reason"] = error_label(error)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--log", action="store_true", help="append to the local JSON Lines log")
    args = parser.parse_args()
    record = observe(args.url)
    # ASCII escapes keep console output usable on hosts with legacy encodings.
    print(json.dumps(record))
    if args.log:
        try:
            LOG_FILE.parent.mkdir(mode=0o700, exist_ok=True)
            with LOG_FILE.open("a", encoding="utf-8", newline="\n") as log:
                log.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as error:
            parser.exit(1, f"Could not write the observation log ({type(error).__name__})\n")
    return 0 if record["result"] in {"observed", "redirect"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
