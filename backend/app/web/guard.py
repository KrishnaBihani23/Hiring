"""Blocks requests to private, internal and otherwise non-public addresses.

Two layers:
1. `check_url` before every request and every redirect hop: http/https only,
   standard ports only, no credentials in the URL, and every address the
   host name resolves to must be public.
2. `GuardedBackend` at connect time: resolves the name again, checks every
   address again and connects to the checked IP itself. A DNS answer that
   changes between check and connect ("DNS rebinding") therefore still
   cannot reach a private address. TLS still verifies the real host name.
"""

import ipaddress
import socket
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit

import httpcore

Resolver = Callable[[str, int], list[str]]

ALLOWED_PORTS = {80, 443}


class BlockedURL(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def system_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


def is_public_ip(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if isinstance(ip, ipaddress.IPv6Address) and ip.sixtofour:
        ip = ip.sixtofour
    return bool(
        ip.is_global
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_private
        and not ip.is_unspecified
        # 100.64.0.0/10 (carrier-grade NAT) is not global, but be explicit.
        and ip not in ipaddress.ip_network("100.64.0.0/10")
    )


def _literal_ip(host: str) -> str | None:
    try:
        return str(ipaddress.ip_address(host.strip("[]")))
    except ValueError:
        return None


def resolve_public(host: str, port: int, resolver: Resolver) -> list[str]:
    """All addresses for host, or BlockedURL if any is not public."""
    literal = _literal_ip(host)
    if literal:
        addresses = [literal]
    else:
        lowered = host.lower().rstrip(".")
        if lowered == "localhost" or lowered.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
            raise BlockedURL("private_host")
        try:
            addresses = resolver(host, port)
        except (OSError, UnicodeError) as exc:
            raise BlockedURL("dns_failed") from exc
    if not addresses:
        raise BlockedURL("dns_failed")
    if not all(is_public_ip(a) for a in addresses):
        raise BlockedURL("private_address")
    return addresses


def check_url(url: str, resolver: Resolver = system_resolver) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise BlockedURL("bad_scheme")
    if parts.username or parts.password:
        raise BlockedURL("credentials_in_url")
    if not parts.hostname:
        raise BlockedURL("no_host")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise BlockedURL("bad_port") from exc
    if port not in ALLOWED_PORTS:
        raise BlockedURL("bad_port")
    resolve_public(parts.hostname, port, resolver)


class GuardedBackend(httpcore.SyncBackend):
    """Connects only to public addresses, re-checked at connect time."""

    def __init__(self, resolver: Resolver = system_resolver) -> None:
        self.resolver = resolver

    def connect_tcp(self, host: str, port: int, timeout: float | None = None,
                    local_address: str | None = None,
                    socket_options: Iterable | None = None) -> httpcore.NetworkStream:
        if port not in ALLOWED_PORTS:
            raise httpcore.ConnectError("blocked: port not allowed")
        try:
            addresses = resolve_public(host, port, self.resolver)
        except BlockedURL as exc:
            raise httpcore.ConnectError(f"blocked: {exc.reason}") from exc
        last_error: Exception | None = None
        for address in addresses:
            try:
                return super().connect_tcp(address, port, timeout=timeout, local_address=local_address,
                                           socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_error = exc
        raise last_error or httpcore.ConnectError("connect failed")

    def connect_unix_socket(self, *args, **kwargs):  # pragma: no cover - never allowed
        raise httpcore.ConnectError("blocked: unix sockets")
