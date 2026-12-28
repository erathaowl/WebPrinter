"""URL policy checks without outbound network traffic."""

import io
import socket
from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from PIL import Image

import embedded_document as documents


@pytest.fixture
def policy(monkeypatch):
    monkeypatch.setattr(documents, "os", MagicMock(getenv=lambda key, default: default))
    return documents.URLPolicy.from_env()


def test_defaults(policy):
    assert policy.https_only and policy.standard_ports_only and policy.ipv4_only
    assert policy.public_only and policy.validate_content
    assert policy.max_redirects == 0
    assert policy.max_bytes == 25 * 1024**2
    assert policy.viewer_bytes == 64 * 1024
    assert (policy.socket_timeout, policy.download_timeout) == (10, 30)
    assert policy.allowed_types == set(documents.MIME_TYPES)


def test_custom_policy(monkeypatch):
    values = {
        "HTTPS_ONLY": "false", "STANDARD_PORTS_ONLY": "false", "IPV4_ONLY": "false",
        "PUBLIC_ONLY": "false", "VALIDATE_CONTENT": "false", "MAX_REDIRECTS": "2",
        "MAX_MIB": "7", "MAX_VIEWER_KIB": "8", "SOCKET_TIMEOUT": "4", "DOWNLOAD_TIMEOUT": "9",
        "ALLOWED_TYPES": ".PDF, jpeg, image/png, text/plain",
    }
    for key, value in values.items():
        monkeypatch.setenv(f"WEBPRINTER_URL_{key}", value)
    policy = documents.URLPolicy.from_env()
    assert not any((policy.https_only, policy.standard_ports_only, policy.ipv4_only,
                    policy.public_only, policy.validate_content))
    assert policy.max_redirects == 2
    assert policy.max_bytes == 7 * 1024**2
    assert policy.viewer_bytes == 8192
    assert (policy.socket_timeout, policy.download_timeout) == (4, 9)
    assert policy.allowed_types == {"pdf", "jpg", "png", "txt"}


@pytest.mark.parametrize("key,value", [
    ("ALLOWED_TYPES", "pdf,exe"), ("ALLOWED_TYPES", ""), ("PUBLIC_ONLY", "maybe"),
    ("MAX_MIB", "0"), ("MAX_REDIRECTS", "-1"), ("DOWNLOAD_TIMEOUT", "infinite"),
])
def test_invalid_policy(monkeypatch, key, value):
    monkeypatch.setenv(f"WEBPRINTER_URL_{key}", value)
    with pytest.raises(ValueError):
        documents.URLPolicy.from_env()


def test_viewer_scope(policy):
    page = b'<embed type="image/jpeg" src="https://example.org/download">'
    assert documents.viewer_document(io.BytesIO(page), policy) == ("https://example.org/download", "jpg")
    assert documents.viewer_document(io.BytesIO(page), replace(policy, viewer_bytes=10)) is None
    for data in (page * 2, b"Printable text" + page):
        source = io.BytesIO(data)
        assert documents.viewer_document(source, policy) is None
        assert source.read() == data


@pytest.fixture
def network(monkeypatch):
    net = MagicMock(spec=socket)
    net.AF_INET = socket.AF_INET
    net.AF_UNSPEC = socket.AF_UNSPEC
    net.getaddrinfo.return_value = [(socket.AF_INET, 1, 6, "", ("93.184.216.34", 443))]
    net.socket.return_value = MagicMock()
    monkeypatch.setattr(documents, "socket", net)
    tls = MagicMock()
    tls.create_default_context.return_value.wrap_socket.return_value = net.socket.return_value
    monkeypatch.setattr(documents, "ssl", tls)
    return net


def response(body=b"%PDF-1.7"):
    return io.BytesIO(f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)


def redirect(target):
    return io.BytesIO(f"HTTP/1.1 302 Found\r\nLocation: {target}\r\n\r\n".encode())


def download(policy, url="https://example.org/doc", extension="pdf"):
    dest = io.BytesIO()
    documents.download_document(url, extension, dest, policy)
    return dest.getvalue()


@pytest.mark.parametrize("url", ["file:///doc", "https://user@example.org/doc", "https://host:0/doc"])
def test_forbidden_urls(policy, network, url):
    with pytest.raises(ValueError):
        download(policy, url)
    network.getaddrinfo.assert_not_called()


def test_http_and_ports_are_independent(policy, network):
    raw = network.socket.return_value
    for url in ("http://example.org/", "https://example.org:8080/doc"):
        with pytest.raises(ValueError):
            download(policy, url)
    network.socket.assert_not_called()
    raw.makefile.side_effect = [response(), response()]
    download(replace(policy, https_only=False), "http://example.org/")
    raw.connect.assert_called_with(("93.184.216.34", 80))
    download(replace(policy, standard_ports_only=False, socket_timeout=5), "https://example.org:8080/doc")
    raw.connect.assert_called_with(("93.184.216.34", 8080))
    raw.settimeout.assert_called_with(5)


def test_ip_policy(policy, network):
    network.getaddrinfo.return_value = [(socket.AF_INET, 1, 6, "", ("192.168.1.1", 443))]
    with pytest.raises(ValueError):
        download(policy)
    assert network.getaddrinfo.call_args.args[2] == socket.AF_INET
    private = replace(policy, public_only=False)
    network.socket.return_value.makefile.side_effect = [response(), response()]
    download(private)
    for address in ("127.0.0.1", "169.254.169.254", "224.0.0.1"):
        network.getaddrinfo.return_value = [(socket.AF_INET, 1, 6, "", (address, 443))]
        with pytest.raises(ValueError):
            download(private)
    network.getaddrinfo.return_value = [(socket.AF_INET6, 1, 6, "", ("2606:4700:4700::1111", 443, 0, 0))]
    download(replace(policy, ipv4_only=False))
    assert network.getaddrinfo.call_args.args[2] == socket.AF_UNSPEC


def test_redirect_limits_and_revalidation(policy, network):
    raw = network.socket.return_value
    raw.makefile.side_effect = [redirect("/doc"), redirect("/final"), response(),
                                redirect("http://example.org/"), redirect("/1"), redirect("/2")]
    with pytest.raises(ValueError):
        download(policy)
    one = replace(policy, max_redirects=1)
    assert download(one) == b"%PDF-1.7"
    assert b"GET /final " in raw.sendall.call_args.args[0]
    with pytest.raises(ValueError):
        download(one)
    with pytest.raises(ValueError):
        download(one)
    assert raw.connect.call_count == 6


def test_redirect_rechecks_dns(policy, network):
    network.getaddrinfo.side_effect = [network.getaddrinfo.return_value,
                                       [(socket.AF_INET, 1, 6, "", ("10.0.0.1", 443))]]
    network.socket.return_value.makefile.return_value = redirect("/next")
    with pytest.raises(ValueError):
        download(replace(policy, max_redirects=1))
    assert network.socket.call_count == 1


def test_transfer_limits(policy, network, monkeypatch):
    network.socket.return_value.makefile.side_effect = [response(), response(),
        io.BytesIO(b"HTTP/1.1 200 OK\r\nContent-Length: 99\r\n\r\n%PDF-1.7")]
    with pytest.raises(ValueError):
        download(replace(policy, max_bytes=5))
    with monkeypatch.context() as patch:
        patch.setattr(documents, "time", MagicMock(monotonic=MagicMock(side_effect=[0, 2])))
        with pytest.raises(ValueError, match="Impossibile"):
            download(replace(policy, download_timeout=1))
    with pytest.raises(ValueError):
        download(policy)


def test_response_type_cannot_bypass_allowlist(policy, network):
    network.socket.return_value.makefile.return_value = io.BytesIO(
        b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<html>"
    )
    restricted = replace(policy, allowed_types=frozenset({"txt"}), validate_content=False)
    with pytest.raises(ValueError, match="Tipo di risposta"):
        download(restricted, extension="txt")


def test_size_limit_without_content_length(policy, network):
    network.socket.return_value.makefile.return_value = io.BytesIO(
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\n%PDF-\r\n3\r\n1.7\r\n0\r\n\r\n"
    )
    with pytest.raises(ValueError, match="limite di download"):
        download(replace(policy, max_bytes=6))


def test_content_validation(policy, network):
    image = io.BytesIO()
    Image.new("RGB", (5, 5)).save(image, format="PNG")
    network.socket.return_value.makefile.side_effect = [response(b"<html>"), response(b"<html>"),
        response(image.getvalue()), response(image.getvalue()), response(b"%PDF-1.7")]
    with pytest.raises(ValueError):
        download(policy)
    assert download(replace(policy, validate_content=False)) == b"<html>"
    assert download(policy, extension="png") == image.getvalue()
    with pytest.raises(ValueError):
        download(policy, extension="jpg")
    with pytest.raises(ValueError):
        download(policy, extension="txt")


@pytest.mark.parametrize("data,html", [
    (b"\xef\xbb\xbf  https://example.org/a.JPEG?k=1&x=2#p\r\n", False),
    (b"<title>Image</title><p>https://example.org/a.JPEG?k=1&amp;x=2#p</p>", True),
    (b'<a href="https://example.org/a.JPEG?k=1&amp;x=2#p">https://example.org/a.JPEG?k=1&amp;x=2#p</a>', True),
])
def test_url_only(policy, data, html):
    source = io.BytesIO(data)
    assert documents.viewer_document(source, policy, html=html) == ("https://example.org/a.JPEG?k=1&x=2#p", "jpg")
    assert source.read() == data
    with pytest.raises(ValueError, match="non consentito"):
        documents.viewer_document(io.BytesIO(data), replace(policy, allowed_types={"pdf"}), html=html)


@pytest.mark.parametrize("data", [
    b"See https://example.org/doc.pdf", b"https://example.org/a.jpg\nhttps://example.org/b.jpg",
    b"https://example.org/a.exe", b"https://example.org/download?file=a.png",
    b"<p>https://example.org/a.jpg</p><p>https://example.org/b.jpg</p>",
    b'<a href="https://example.org/b.jpg">https://example.org/a.jpg</a>',
    b'<a href="https://example.org/a.jpg">Photo</a>',
])
def test_ordinary_content(policy, data):
    assert documents.viewer_document(io.BytesIO(data), policy) is None
    assert documents.viewer_document(io.BytesIO(data), policy, html=False) is None
