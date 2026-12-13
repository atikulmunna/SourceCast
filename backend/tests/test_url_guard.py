import socket

import pytest

from app.core.exceptions import UnprocessableException
from app.services import source_preview_service, url_guard
from app.services.url_guard import UnsafeUrlError, check_public_url, is_public_address


def resolves_to(*addresses: str):
    async def resolve(host: str, port: int) -> list[str]:
        return list(addresses)

    return resolve


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",  # loopback
        "10.0.0.5",  # private
        "172.18.0.3",  # a Docker network
        "192.168.1.20",  # private
        "169.254.169.254",  # EC2 instance metadata (link-local)
        "100.64.0.1",  # carrier-grade NAT
        "0.0.0.0",
        "224.0.0.1",  # multicast
        "::1",
        "fe80::1%eth0",  # link-local with a zone
        "fd00::1",  # unique local
        "::ffff:127.0.0.1",  # IPv4-mapped loopback
        "::ffff:169.254.169.254",
    ],
)
def test_internal_addresses_are_not_public(address: str) -> None:
    assert is_public_address(address) is False


@pytest.mark.parametrize("address", ["93.184.215.14", "8.8.8.8", "2606:4700:4700::1111"])
def test_public_addresses_are_public(address: str) -> None:
    assert is_public_address(address) is True


async def test_a_host_with_only_public_addresses_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(url_guard, "resolve", resolves_to("93.184.215.14", "2606:4700:4700::1111"))

    await check_public_url("https://podcasts.example.com/episode.mp3")


async def test_one_internal_address_among_public_ones_is_enough_to_refuse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(url_guard, "resolve", resolves_to("93.184.215.14", "10.0.0.5"))

    with pytest.raises(UnsafeUrlError, match="private or internal network"):
        await check_public_url("https://rebind.example.com/a.mp3")


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("file:///etc/passwd", "Only http and https"),
        ("ftp://example.com/a.mp3", "Only http and https"),
        ("gopher://example.com/", "Only http and https"),
        ("https:///no-host", "no host"),
        ("http://example.com:99999/", "not a valid web address"),
    ],
)
async def test_other_schemes_and_malformed_links_are_refused(url: str, message: str) -> None:
    with pytest.raises(UnsafeUrlError, match=message):
        await check_public_url(url)


async def test_a_host_that_does_not_resolve_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    async def nxdomain(host: str, port: int) -> list[str]:
        raise socket.gaierror(8, "nodename nor servname provided")

    monkeypatch.setattr(url_guard, "resolve", nxdomain)

    with pytest.raises(UnsafeUrlError, match="Could not find the server nowhere.invalid"):
        await check_public_url("https://nowhere.invalid/a.mp3")


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000/api/v1/auth/me",
        "http://127.0.0.1/",
        "http://2130706433/",  # 127.0.0.1 as one number
        "http://0x7f000001/",  # and in hex
        "http://[::1]:6333/collections",
        "http://169.254.169.254/latest/meta-data/",
    ],
)
async def test_the_real_resolver_sees_through_names_and_numeric_forms(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    # No network needed: these never leave the machine's resolver.
    monkeypatch.setattr(url_guard, "resolve", url_guard.system_resolve)

    with pytest.raises(UnsafeUrlError, match="private or internal network"):
        await check_public_url(url)


async def test_private_addresses_are_allowed_only_when_turned_on_for_local_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(url_guard.settings, "ALLOW_PRIVATE_SOURCE_URLS", True)
    monkeypatch.setattr(url_guard, "resolve", resolves_to("127.0.0.1"))

    await check_public_url("http://localhost:8765/long.mp3")
    with pytest.raises(UnsafeUrlError, match="Only http and https"):
        await check_public_url("file:///etc/passwd")


async def test_preview_refuses_an_internal_url_before_yt_dlp_sees_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(url_guard, "resolve", resolves_to("169.254.169.254"))

    def must_not_run(url):
        raise AssertionError("yt-dlp must not fetch an internal URL")

    monkeypatch.setattr(source_preview_service, "_extract_info", must_not_run)

    with pytest.raises(UnprocessableException) as raised:
        await source_preview_service.preview_source("http://metadata.example/latest/meta-data/")

    assert raised.value.status_code == 422
    assert "private or internal network" in raised.value.detail
