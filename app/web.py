"""Reading a public web page safely: only http(s), only public addresses, redirects checked one by one. From the Greatodeal CRM."""

import ipaddress
import re
import socket
from urllib.parse import urljoin, urlparse

import httpx

MAX_BYTES = 600_000
AGENT = "Mozilla/5.0 (compatible; FinanceCarCRM/1.0; business contact reader)"


def _public(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return bool(infos)


def fetch(url: str) -> str:
    if not re.match(r"^https?://", url, flags=re.I):
        url = "https://" + url
    for _ in range(4):
        parts = urlparse(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or not _public(parts.hostname):
            raise ValueError("That address cannot be read.")
        with httpx.Client(timeout=12, follow_redirects=False, headers={"User-Agent": AGENT}) as http:
            with http.stream("GET", url) as r:
                if r.status_code in {301, 302, 303, 307, 308} and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code >= 400:
                    raise ValueError(f"The website answered {r.status_code}.")
                raw = b""
                for chunk in r.iter_bytes():
                    raw += chunk
                    if len(raw) > MAX_BYTES:
                        break
                return raw.decode(r.encoding or "utf-8", errors="replace")
    raise ValueError("Too many redirects.")


def to_text(page: str) -> str:
    page = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", page)
    page = re.sub(r"<[^>]+>", " ", page)
    page = page.replace("&nbsp;", " ").replace("&#160;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", page).strip()


def links(page: str, base: str, words: tuple[str, ...], most: int = 3) -> list[str]:
    """Links on the same website whose address has one of the words."""
    host = urlparse(base).hostname
    out: list[str] = []
    for href in re.findall(r'href=["\']([^"\'#]+)["\']', page, flags=re.I):
        url = urljoin(base, href)
        if urlparse(url).hostname == host and any(w in url.lower() for w in words) and url not in out and url.rstrip("/") != base.rstrip("/"):
            out.append(url)
        if len(out) >= most:
            break
    return out
