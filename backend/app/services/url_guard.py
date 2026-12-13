"""Refuse source URLs that point inside the server's own network.

The server fetches whatever URL a user adds, so without this a user could make
it read the EC2 instance metadata service (169.254.169.254), the other
containers on the Docker network, or anything on localhost.

The host is resolved with the system resolver, the same one yt-dlp uses, so
names such as `localhost` or `backend`, and odd numeric forms such as
`2130706433` (127.0.0.1), are judged by the addresses they really reach. Every
address must be public.

Limits: yt-dlp follows redirects and fetches further URLs it finds (such as the
enclosures in a feed) without asking us, and a hostile DNS server can answer
differently a moment later. Requiring IMDSv2 with a hop limit of 1 on the
instance (task 3.5) keeps the metadata service out of reach of the containers
even then.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from app.core.config import settings

ALLOWED_SCHEMES = ("http", "https")


class UnsafeUrlError(Exception):
    """The URL is not one the server may fetch."""

    error_code = "URL_NOT_ALLOWED"


def is_public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])  # drop an IPv6 zone such as %eth0
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


async def system_resolve(host: str, port: int) -> list[str]:
    """The addresses `host` resolves to, from the system resolver."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


# Tests replace this; see tests/conftest.py.
resolve = system_resolve


async def check_public_url(url: str) -> None:
    """Raise UnsafeUrlError unless `url` is http(s) and its host is public."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError as exc:
        raise UnsafeUrlError("This link is not a valid web address.") from exc
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeUrlError("Only http and https links are supported.")
    host = parts.hostname
    if not host:
        raise UnsafeUrlError("This link has no host name.")
    if settings.ALLOW_PRIVATE_SOURCE_URLS:
        return

    default_port = 443 if parts.scheme.lower() == "https" else 80
    try:
        addresses = await resolve(host, port or default_port)
    except (socket.gaierror, UnicodeError) as exc:
        raise UnsafeUrlError(f"Could not find the server {host}.") from exc
    if not addresses or not all(is_public_address(address) for address in addresses):
        raise UnsafeUrlError(
            "This link points to a private or internal network address, which "
            "SourceCast does not fetch."
        )
