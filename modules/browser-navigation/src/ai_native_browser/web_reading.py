"""Bounded, read-only retrieval of a single explicit public web page."""

from __future__ import annotations

import http.client
import ipaddress
import queue
import re
import socket
import ssl
import threading
import time
import zlib
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit, urlunsplit


class WebReadError(Exception):
    """A stable, non-sensitive public error code."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class WebReadResult:
    requested_url: str
    final_url: str
    title: str
    text: str
    truncated: bool
    partial: bool
    limitations: tuple[str, ...]


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict[str, str]
    body: bytes
    truncated: bool = False


def _url(value: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) > 4096
        or any(ord(c) < 33 or ord(c) == 127 for c in value)
    ):
        raise WebReadError("invalid_url")
    try:
        p = urlsplit(value)
        if (
            p.scheme.lower() not in ("http", "https")
            or not p.hostname
            or p.username is not None
            or p.password is not None
        ):
            raise ValueError()
        if p.port is not None and not 1 <= p.port <= 65535:
            raise ValueError()
        host = p.hostname.encode("idna").decode("ascii")
        # Zone IDs are local interface selectors and must never be accepted.
        if "%" in host or "\\" in value:
            raise ValueError()
        netloc = ("[" + host + "]" if ":" in host else host) + (
            (":" + str(p.port)) if p.port else ""
        )
        return urlunsplit(
            (
                p.scheme.lower(),
                netloc,
                quote(p.path or "/", safe="/%:@!$&'()*+,;=-._~"),
                quote(p.query, safe="/%?:@!$&'()*+,;=-._~"),
                "",
            )
        )
    except (ValueError, UnicodeError):
        raise WebReadError("invalid_url") from None


def _public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
        if isinstance(ip, ipaddress.IPv6Address):
            if ip.ipv4_mapped:
                ip = ip.ipv4_mapped
            elif (
                ip.sixtofour
                or ip.teredo
                or ip in ipaddress.ip_network("64:ff9b::/96")
                or ip in ipaddress.ip_network("64:ff9b:1::/48")
            ):
                return False
        return ip.is_global and not ip.is_multicast and not ip.is_unspecified
    except ValueError:
        return False


_DNS_SLOTS = threading.BoundedSemaphore(16)


def _resolve(host: str, port: int, timeout: float):
    if timeout <= 0:
        raise WebReadError("timeout")
    if not _DNS_SLOTS.acquire(blocking=False):
        raise WebReadError("network_error")
    result = queue.Queue(maxsize=1)

    def run():
        try:
            result.put((True, socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
        except OSError:
            result.put((False, None))
        finally:
            _DNS_SLOTS.release()

    threading.Thread(target=run, daemon=True).start()
    try:
        ok, records = result.get(timeout=max(0.001, timeout))
    except queue.Empty:
        raise WebReadError("timeout") from None
    if not ok or not records:
        raise WebReadError("network_error")
    # Fail closed if even one answer is non-public, and connect to the checked IP.
    if any(not _public(record[4][0]) for record in records):
        raise WebReadError("address_blocked")
    return records


class PublicTransport:
    """No proxies, credentials, cookies, or second DNS lookup during connect."""

    def fetch(self, url: str, deadline: float, max_bytes: int) -> Response:
        p = urlsplit(url)
        host = p.hostname
        port = p.port or (443 if p.scheme == "https" else 80)
        records = _resolve(host, port, deadline - time.monotonic())
        sock = None
        timer = None
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WebReadError("timeout")

            def expire():
                active = sock
                if active is None:
                    return
                try:
                    active.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    active.close()
                except OSError:
                    pass

            timer = threading.Timer(remaining, expire)
            timer.daemon = True
            timer.start()
            last_timeout = False
            # Retry only TCP connection setup, before sending any request. Every
            # candidate comes from the one DNS response validated by _resolve.
            for family, kind, proto, _, sockaddr in records[:16]:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise WebReadError("timeout")
                try:
                    sock = socket.socket(family, kind, proto)
                    sock.settimeout(min(remaining, 2.0))
                    sock.connect(sockaddr)
                    break
                except OSError as error:
                    last_timeout = isinstance(error, TimeoutError)
                    if sock is not None:
                        sock.close()
                        sock = None
            else:
                raise WebReadError("timeout" if last_timeout else "network_error")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WebReadError("timeout")
            sock.settimeout(remaining)
            if p.scheme == "https":
                sock = ssl.create_default_context().wrap_socket(
                    sock, server_hostname=host, do_handshake_on_connect=False
                )
                sock.do_handshake()
            authority = p.netloc
            target = (p.path or "/") + (("?" + p.query) if p.query else "")
            request = f"GET {target} HTTP/1.1\r\nHost: {authority}\r\nUser-Agent: AI-Native-WebReader/1.0\r\nAccept: text/html, text/plain\r\nAccept-Encoding: gzip, deflate\r\nConnection: close\r\n\r\n"
            sock.sendall(request.encode("ascii"))
            response = http.client.HTTPResponse(sock)
            response.begin()
            headers = {k.lower(): v for k, v in response.getheaders()}
            chunks = []
            size = 0
            while size <= max_bytes:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise WebReadError("timeout")
                sock.settimeout(remaining)
                chunk = response.read(min(16384, max_bytes + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
            body = b"".join(chunks)
            return Response(
                response.status, headers, body[:max_bytes], len(body) > max_bytes
            )
        except WebReadError:
            raise
        except ssl.SSLCertVerificationError:
            raise WebReadError("tls_verification_failed") from None
        except TimeoutError:
            raise WebReadError("timeout") from None
        except (OSError, ValueError, UnicodeError, http.client.HTTPException):
            raise WebReadError(
                "timeout" if time.monotonic() >= deadline else "network_error"
            ) from None
        finally:
            if timer is not None:
                timer.cancel()
            if sock is not None:
                sock.close()


class _Text(HTMLParser):
    SKIP = {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "canvas",
        "head",
        "nav",
        "footer",
    }
    BLOCK = {
        "p",
        "div",
        "article",
        "main",
        "section",
        "li",
        "h1",
        "h2",
        "h3",
        "h4",
        "br",
        "tr",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.parts = []
        self.title = []
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attributes = dict(attrs)
        hidden = (
            "hidden" in attributes
            or (attributes.get("aria-hidden") or "").lower() == "true"
            or bool(
                re.search(
                    r"(?:display\s*:\s*none|visibility\s*:\s*hidden)",
                    (attributes.get("style") or ""),
                    re.IGNORECASE,
                )
            )
        )
        if tag == "title":
            self.in_title = True
        if tag not in {
            "br",
            "img",
            "meta",
            "link",
            "input",
            "hr",
            "source",
            "wbr",
            "area",
            "base",
            "embed",
            "param",
            "track",
            "col",
        }:
            self.stack.append(
                (
                    tag,
                    hidden
                    or tag in self.SKIP
                    or (self.stack[-1][1] if self.stack else False),
                )
            )
        if tag in self.BLOCK and not self._skipped():
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break
        if tag in self.BLOCK and not self._skipped():
            self.parts.append("\n")

    def _skipped(self):
        return bool(self.stack and self.stack[-1][1])

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        elif not self._skipped():
            self.parts.append(data)


def _clean(text: str) -> str:
    return "\n".join(
        line
        for line in (re.sub(r"\s+", " ", s).strip() for s in text.splitlines())
        if line
    )


class WebReader:
    def __init__(
        self,
        *,
        transport=None,
        timeout=10.0,
        max_bytes=524288,
        max_text=24000,
        max_redirects=4,
    ):
        self.transport = transport or PublicTransport()
        self.timeout = min(max(float(timeout), 0.1), 30.0)
        self.max_bytes = min(max(int(max_bytes), 1), 1048576)
        self.max_text = min(max(int(max_text), 1), 24000)
        self.max_redirects = min(max(int(max_redirects), 0), 5)

    def read(self, url: str) -> WebReadResult:
        requested = current = _url(url)
        deadline = time.monotonic() + self.timeout
        for redirects in range(self.max_redirects + 1):
            if time.monotonic() >= deadline:
                raise WebReadError("timeout")
            response = self.transport.fetch(current, deadline, self.max_bytes)
            if response.status in (301, 302, 303, 307, 308):
                if redirects == self.max_redirects:
                    raise WebReadError("too_many_redirects")
                location = response.headers.get("location")
                if not location:
                    raise WebReadError("invalid_redirect")
                current = _url(urljoin(current, location))
                continue
            break
        if response.status != 200:
            raise WebReadError(
                "http_" + str(response.status)
                if response.status in (403, 404, 429)
                else "http_error"
            )
        content_type = (
            response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        )
        if content_type not in ("text/html", "text/plain"):
            raise WebReadError("unsupported_content_type")
        data = response.body
        encoding = response.headers.get("content-encoding", "").strip().lower()
        truncated = response.truncated
        if encoding:
            if encoding not in ("gzip", "deflate"):
                raise WebReadError("unsupported_encoding")
            try:
                decoder = zlib.decompressobj(
                    16 + zlib.MAX_WBITS if encoding == "gzip" else zlib.MAX_WBITS
                )
                data = decoder.decompress(data, self.max_bytes + 1)
                truncated |= (
                    len(data) > self.max_bytes
                    or bool(decoder.unconsumed_tail)
                    or not decoder.eof
                )
                data = data[: self.max_bytes]
            except zlib.error:
                raise WebReadError("invalid_response") from None
        match = re.search(
            r'charset\s*=\s*["\']?([\w.\-]+)',
            response.headers.get("content-type", ""),
            re.IGNORECASE,
        )
        charset = match.group(1) if match else "utf-8"
        try:
            decoded = data.decode(charset, errors="replace")
        except LookupError:
            raise WebReadError("unsupported_charset") from None
        if content_type == "text/html":
            parser = _Text()
            try:
                parser.feed(decoded)
            except (ValueError, AssertionError):
                raise WebReadError("invalid_response") from None
            title, text = (
                _clean(" ".join(parser.title))[:500],
                _clean("".join(parser.parts)),
            )
        else:
            title, text = "", _clean(decoded)
        if not text:
            raise WebReadError("no_readable_text")
        truncated |= len(text) > self.max_text
        text = text[: self.max_text]
        limitations = ["javascript_not_executed"] if content_type == "text/html" else []
        if truncated:
            limitations.append("content_truncated")
        return WebReadResult(
            requested, current, title, text, truncated, truncated, tuple(limitations)
        )
