"""Keeps the browser on the public web: no local files, no services on your machine or network."""

import ipaddress
import socket
from urllib.parse import urlsplit


def check_public_url(url: str) -> str:
    """Returns url, or raises ValueError if it isn't an http(s) address on the public internet."""
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"}:
        raise ValueError("Only http:// and https:// addresses can be opened.")
    if parts.username or parts.password:
        raise ValueError("Addresses containing a user name or password are not allowed.")
    if not parts.hostname:
        raise ValueError("That is not a valid web address.")
    public_addresses(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    return url.strip()


def public_addresses(host: str, port: int) -> list[str]:
    """The addresses of host, or ValueError if any of them is not on the public internet."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise ValueError(f"Couldn't find the site {host}.") from None
    found = []
    for info in infos:
        address = ipaddress.ip_address(info[4][0].split("%")[0])
        mapped = getattr(address, "ipv4_mapped", None)
        if not (mapped or address).is_global:
            raise ValueError(f"{host} is a private or local address, which Jarvis won't open.")
        found.append(str(address))
    return found
