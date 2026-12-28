"""Recognize a single embedded document and download it under the URL policy."""

import http.client
import ipaddress
import logging
import os
import socket
import ssl
import time
from contextlib import closing
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urljoin, urlsplit

from PIL import Image, UnidentifiedImageError


logger = logging.getLogger("webprinter")

MIME_TYPES = {
    "pdf": "application/pdf", "txt": "text/plain", "md": "text/markdown", "html": "text/html",
    "png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp",
    "tif": "image/tiff", "webp": "image/webp", "heic": "image/heic", "heif": "image/heif",
}
ALIASES = {"jpeg": "jpg", "tiff": "tif", "htm": "html"}
IMAGE_FORMATS = {"jpg": "JPEG", "tif": "TIFF", "heic": "HEIF"}
PRIVATE_NETWORKS = tuple(ipaddress.ip_network(cidr) for cidr in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7",
))


def _file_type(value: str) -> str:
    value = value.strip().lower().removeprefix(".")
    for extension, mime in MIME_TYPES.items():
        if value == mime:
            return extension
    return ALIASES.get(value, value)


def _flag(name: str) -> bool:
    key = f"WEBPRINTER_URL_{name}"
    value = os.getenv(key, "true").strip().lower()
    if value not in {"true", "false"}:
        raise ValueError(f"{key} must be true or false")
    return value == "true"


def _number(name: str, default: int) -> int:
    key = f"WEBPRINTER_URL_{name}"
    value = int(os.getenv(key, str(default)))
    if value < (0 if name == "MAX_REDIRECTS" else 1):
        raise ValueError(f"Invalid {key}: {value}")
    return value


@dataclass(frozen=True)
class URLPolicy:
    https_only: bool
    standard_ports_only: bool
    ipv4_only: bool
    public_only: bool
    validate_content: bool
    max_redirects: int
    max_bytes: int
    viewer_bytes: int
    socket_timeout: int
    download_timeout: int
    allowed_types: frozenset[str]

    @classmethod
    def from_env(cls):
        types = os.getenv("WEBPRINTER_URL_ALLOWED_TYPES", "*").strip()
        allowed = frozenset(MIME_TYPES) if types == "*" else frozenset(_file_type(t) for t in types.split(","))
        if not allowed.issubset(MIME_TYPES):
            raise ValueError(f"Invalid WEBPRINTER_URL_ALLOWED_TYPES: {types}")
        return cls(
            https_only=_flag("HTTPS_ONLY"),
            standard_ports_only=_flag("STANDARD_PORTS_ONLY"),
            ipv4_only=_flag("IPV4_ONLY"),
            public_only=_flag("PUBLIC_ONLY"),
            validate_content=_flag("VALIDATE_CONTENT"),
            max_redirects=_number("MAX_REDIRECTS", 0),
            max_bytes=_number("MAX_MIB", 25) * 1024 * 1024,
            viewer_bytes=_number("MAX_VIEWER_KIB", 64) * 1024,
            socket_timeout=_number("SOCKET_TIMEOUT", 10),
            download_timeout=_number("DOWNLOAD_TIMEOUT", 30),
            allowed_types=allowed,
        )


class _ViewerParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.embeds = []
        self.text = []
        self.links = []
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script", "title"}:
            self.hidden = True
        if tag == "a":
            self.links.append(dict(attrs).get("href"))
        if tag == "embed":
            self.embeds.append(dict(attrs))

    def handle_endtag(self, tag):
        if tag in {"style", "script", "title"}:
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.text.append(data.strip())


def viewer_document(source: BinaryIO, policy: URLPolicy, *, html: bool = True) -> tuple[str, str] | None:
    page = source.read(policy.viewer_bytes + 1)
    source.seek(0)
    if len(page) > policy.viewer_bytes:
        return None
    content = page.decode("utf-8-sig", errors="replace").strip()
    parser = _ViewerParser()
    if html:
        parser.feed(content)
        parser.close()
        content = " ".join(parser.text)

    if parser.embeds:
        if content or len(parser.embeds) != 1:
            return None
        embed = parser.embeds[0]
        url = embed.get("src")
        if not url:
            return None
        mime = (embed.get("type") or "").split(";")[0].strip().lower()
        if not mime or mime == "application/octet-stream":
            mime = Path(urlsplit(url).path).suffix
        extension = _file_type(mime)
    else:
        url = content
        if not url.lower().startswith(("https://", "http://")) or len(url.split()) != 1:
            return None
        if parser.links and parser.links != [url]:
            return None
        parts = urlsplit(url)
        extension = _file_type(Path(parts.path).suffix)
        if not parts.hostname or extension not in MIME_TYPES:
            return None
    if extension not in policy.allowed_types:
        raise ValueError("Tipo di documento non consentito per il download da URL.")
    return url, extension


def _resolve(host: str, port: int, policy: URLPolicy):
    family = socket.AF_INET if policy.ipv4_only else socket.AF_UNSPEC
    addresses = socket.getaddrinfo(host, port, family, socket.SOCK_STREAM)
    for af, _, _, _, address in addresses:
        ip = ipaddress.ip_address(address[0])
        if ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip.scope_id):
            continue
        public = ip.is_global and not ip.is_multicast and not ip.is_reserved
        if public or (not policy.public_only and any(ip in net for net in PRIVATE_NETWORKS)):
            return af, str(ip)
    raise ValueError("Indirizzo del documento non consentito.")


def _request(url: str, extension: str, policy: URLPolicy, destination: BinaryIO) -> str | None:
    parts = urlsplit(url)
    host = parts.hostname
    if (
        parts.scheme not in {"https", "http"} or not host or parts.username is not None
        or not url.isascii() or "\\" in url or "%" in host
        or any(ord(char) <= 32 or ord(char) == 127 for char in url)
    ):
        raise ValueError("URL del documento non valido.")
    secure = parts.scheme == "https"
    if policy.https_only and not secure:
        raise ValueError("È richiesto un URL HTTPS.")
    standard = 443 if secure else 80
    port = parts.port if parts.port is not None else standard
    if not port or (policy.standard_ports_only and port != standard):
        raise ValueError("Porta del documento non consentita.")

    family, ip = _resolve(host, port, policy)
    target = parts.path or "/"
    if parts.query:
        target += "?" + parts.query
    if secure:
        context = ssl.create_default_context()
        connection = http.client.HTTPSConnection(host, port, timeout=policy.socket_timeout, context=context)
    else:
        connection = http.client.HTTPConnection(host, port, timeout=policy.socket_timeout)
    with closing(connection):
        # Connect only to the checked address, preserving the original Host and TLS name.
        with closing(socket.socket(family, socket.SOCK_STREAM)) as raw:
            raw.settimeout(policy.socket_timeout)
            raw.connect((ip, port))
            connection.sock = context.wrap_socket(raw, server_hostname=host) if secure else raw
            connection.request("GET", target, headers={"Accept": MIME_TYPES[extension]})
            with connection.getresponse() as response:
                logger.debug("Download host=%s HTTP=%s bytes=%s type=%s", host, response.status, response.length, response.getheader("Content-Type"))
                if response.status in {301, 302, 303, 307, 308} and response.getheader("Location"):
                    return urljoin(url, response.getheader("Location"))
                if response.status != 200:
                    raise ValueError(f"Download non riuscito (HTTP {response.status}).")
                mime = response.getheader("Content-Type", "").split(";")[0].strip().lower()
                if mime in MIME_TYPES.values() and _file_type(mime) not in policy.allowed_types:
                    raise ValueError("Tipo di risposta non consentito per il download da URL.")
                _copy_document(response, destination, policy)
    return None


def _copy_document(response: http.client.HTTPResponse, destination: BinaryIO, policy: URLPolicy) -> None:
    if response.length is not None and response.length > policy.max_bytes:
        raise ValueError("Il documento supera il limite di download.")
    deadline = time.monotonic() + policy.download_timeout
    size = 0
    while chunk := response.read1(65536):
        if time.monotonic() > deadline:
            raise TimeoutError
        size += len(chunk)
        if size > policy.max_bytes:
            raise ValueError("Il documento supera il limite di download.")
        destination.write(chunk)
    if not size or response.length:
        raise ValueError("Download vuoto o incompleto.")


def _validate_content(file: BinaryIO, extension: str) -> None:
    file.seek(0)
    if extension == "pdf":
        if file.read(5) == b"%PDF-":
            return
    elif MIME_TYPES[extension].startswith("image/"):
        try:
            with Image.open(file, formats=[IMAGE_FORMATS.get(extension, extension.upper())]) as image:
                image.verify()
            return
        except (UnidentifiedImageError, Image.DecompressionBombError, SyntaxError) as exc:
            raise ValueError("Immagine scaricata non valida.") from exc
    else:
        try:
            text = file.read().decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("Il testo scaricato non è in formato UTF-8.") from exc
        if text.strip() and "\0" not in text and not text.startswith("%PDF-"):
            return
    raise ValueError("Il contenuto scaricato non corrisponde al tipo di documento.")


def download_document(url: str, extension: str, destination: BinaryIO, policy: URLPolicy) -> None:
    try:
        for _ in range(policy.max_redirects + 1):
            redirect = _request(url, extension, policy, destination)
            if redirect is None:
                if policy.validate_content:
                    _validate_content(destination, extension)
                return
            url = redirect
        raise ValueError("Limite di reindirizzamenti superato.")
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError("Impossibile scaricare il documento incorporato. Condividi il file da File.") from exc
