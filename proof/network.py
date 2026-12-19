"""Browser egress for URL checks. Resolve and validate at the socket boundary."""

import ipaddress
import socket
from urllib.parse import urlsplit

import httpcore

DEMO = "https://demo.proofofuse.test"


def validate_url(url, local_origin=""):
    if any(c.isspace() or ord(c) < 32 or c == "\\" for c in url):
        raise ValueError("Malformed address")
    p = urlsplit(url)
    if (
        p.scheme not in ("http", "https")
        or not p.hostname
        or "@" in p.netloc
        or "%" in p.netloc
    ):
        raise ValueError("Invalid web address")
    origin = f"{p.scheme}://{p.netloc}"
    if (
        local_origin
        and origin == local_origin
        and p.hostname in {"127.0.0.1", "localhost", "::1"}
    ):
        return origin
    if p.port not in (None, 80, 443) or p.hostname.rstrip(".").lower().endswith(
        (".local", ".localhost", "localhost")
    ):
        raise ValueError("Non-public address")
    try:
        addr = ipaddress.ip_address(p.hostname)
    except ValueError:
        if "." not in p.hostname:
            raise ValueError("Public host required") from None
    else:
        require_public(addr)
    return origin


def require_public(addr):
    if (
        not addr.is_global
        or addr.is_multicast
        or addr.is_reserved
        or (
            addr.version == 6
            and (
                addr.ipv4_mapped
                or addr.sixtofour
                or addr.teredo
                or addr in ipaddress.ip_network("64:ff9b::/96")
            )
        )
    ):
        raise ValueError("Private network blocked")


class PublicNetwork(httpcore.SyncBackend):
    def __init__(self, local_origin):
        self.local = urlsplit(local_origin)

    def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        if (
            host in {"localhost", "127.0.0.1", "::1"}
            and host == self.local.hostname
            and port
            == (self.local.port or (443 if self.local.scheme == "https" else 80))
        ):
            address = "::1" if host == "::1" else "127.0.0.1"
        else:
            answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            ips = [ipaddress.ip_address(item[4][0]) for item in answers]
            for ip in ips:
                require_public(ip)
            address = str(min(ips, key=lambda ip: ip.version))
        # Connect to a checked literal. httpcore keeps the original TLS name.
        return super().connect_tcp(
            address, port, timeout, local_address, socket_options
        )


class BrowserNetwork:
    def __init__(self, url, local_origin, examples):
        self.origin = validate_url(url, local_origin)
        self.local = local_origin if self.origin == local_origin else ""
        self.examples = examples
        self.pool = httpcore.ConnectionPool(network_backend=PublicNetwork(self.local))
        self.remaining = 32_000_000
        self.requests = 0

    def route(self, route):
        req = route.request
        try:
            origin = validate_url(req.url, self.local)
            if self.origin == DEMO:
                html = (
                    self.examples.get(urlsplit(req.url).path)
                    if origin == DEMO
                    else None
                )
                return (
                    route.fulfill(body=html, content_type="text/html; charset=utf-8")
                    if html
                    else route.abort()
                )
            self.requests += 1
            if (
                self.requests > 160
                or self.remaining <= 0
                or req.method not in {"GET", "HEAD", "POST", "OPTIONS"}
                or (req.method == "POST" and origin != self.origin)
                or (self.local and origin != self.local)
                or req.resource_type in {"media", "websocket", "eventsource"}
            ):
                return route.abort()
            payload = req.post_data_buffer or b""
            if len(payload) > 256000:
                return route.abort()
            headers = {
                k: v
                for k, v in req.all_headers().items()
                if k
                not in {
                    "host",
                    "content-length",
                    "connection",
                    "accept-encoding",
                    "proxy-authorization",
                    "authorization",
                }
            }
            headers["accept-encoding"] = "identity"
            with self.pool.stream(
                req.method,
                req.url,
                headers=headers,
                content=payload,
                extensions={
                    "timeout": dict.fromkeys(["connect", "read", "write", "pool"], 4)
                },
            ) as resp:
                body = bytearray()
                for chunk in resp.iter_stream():
                    self.remaining -= len(chunk)
                    if self.remaining < 0 or len(body) + len(chunk) > 8_000_000:
                        return route.abort()
                    body.extend(chunk)
                outgoing = {
                    k.decode().lower(): v.decode("latin1")
                    for k, v in resp.headers
                    if k.lower()
                    not in (b"connection", b"transfer-encoding", b"content-length")
                }
                return route.fulfill(
                    status=resp.status, headers=outgoing, body=bytes(body)
                )
        except (
            OSError,
            ValueError,
            httpcore.NetworkError,
            httpcore.ProtocolError,
            httpcore.TimeoutException,
            httpcore.ProxyError,
        ):
            return route.abort()
