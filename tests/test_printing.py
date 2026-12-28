"""Regression tests for multi-file printing and image layout."""

from __future__ import annotations

import io
import json
import os
import subprocess
from pathlib import Path
from unittest.mock import MagicMock
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader, PdfWriter

import app as application
import embedded_document
from print_backend import PrintBackendError, prepare_image_pdf


class FakePrinterBackend:
    def __init__(self) -> None:
        self.printed = []

    def list_printers(self) -> list[str]:
        return ["TestPrinter"]

    def print_file(self, file_path, options, progress):
        self.printed.append((file_path.suffix, PdfReader(file_path) if file_path.suffix == ".pdf" else None, options))
        progress(85, "Queued")
        return "TestPrinter-42"


class PendingExecutor:
    def __init__(self) -> None:
        self.job_ids = []

    def submit(self, callback, job_id) -> None:
        self.job_ids.append(job_id)


@pytest.fixture
def service(monkeypatch, tmp_path):
    backend = FakePrinterBackend()
    queue = PendingExecutor()
    monkeypatch.setattr(application, "printer_backend", backend)
    monkeypatch.setattr(application, "backend_boot_error", None)
    monkeypatch.setattr(application, "executor", queue)
    monkeypatch.setattr(application, "jobs", application.JobRegistry())
    monkeypatch.setattr(
        application,
        "uploads",
        application.UploadRegistry(tmp_path / "uploads.sqlite3", tmp_path),
    )
    monkeypatch.setattr(application, "UPLOAD_DIR", tmp_path)
    return TestClient(application.app), backend, queue


def upload(client, name: str, contents: bytes, identifier: str):
    response = client.post(
        "/uploads/chunk",
        data={
            "upload_id": identifier,
            "chunk_index": "0",
            "total_chunks": "1",
            "original_name": name,
            "mime_type": "application/octet-stream",
        },
        files={"chunk": (name, contents)},
    )
    assert response.status_code == 200, response.text
    assert response.json()["completed"]
    return response.json()


def submit(client, ids, **options):
    fields = [("uploaded_file_id", identifier) for identifier in ids]
    fields += [("printer", "TestPrinter")]
    fields += list(options.items())
    return client.post(
        "/jobs",
        content=urlencode(fields),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )


def png_bytes(size=(120, 60)):
    stream = io.BytesIO()
    Image.new("RGB", size, "red").save(stream, format="PNG")
    return stream.getvalue()


def encrypted_pdf(password="correct"):
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.encrypt(password)
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


@pytest.mark.parametrize("printers", [[], ["First", "Second"]])
def test_direct_print_without_printer_requires_one_available(service, monkeypatch, printers):
    client, backend, queue = service
    monkeypatch.setattr(backend, "list_printers", lambda: printers)
    response = client.post("/print", files={"file": ("note.txt", b"hello")})
    assert response.status_code == 400
    assert not queue.job_ids


@pytest.mark.parametrize("data", [{}, {"printer": "TestPrinter"}])
def test_direct_print_without_prior_session(service, data):
    client, backend, queue = service
    response = client.post("/print", data=data, files={"file": ("note.txt", b"hello")})
    assert response.status_code == 202, response.text
    (job_id,) = queue.job_ids
    assert response.json() == {"job_id": job_id, "status": "queued"}
    job = application.jobs.get(job_id)
    assert job.stored_path.read_bytes() == b"hello"
    assert (job.color_mode, job.copies, job.duplex, job.image_mode) == ("bw", 1, False, "fit")
    assert client.get("/uploads").json()["files"] == []
    application.process_print_job(job_id)
    assert backend.printed[0][2].printer == "TestPrinter"
    assert not job.stored_path.exists()


@pytest.mark.parametrize(("extension", "codec"), [("webp", "WEBP"), ("HEIC", "HEIF")])
def test_photo_formats(service, extension, codec):
    client, backend, queue = service
    stream = io.BytesIO()
    Image.new("RGB", (120, 60), "red").save(stream, format=codec)
    result = upload(client, f"photo.{extension}", stream.getvalue(), "uploadphoto0001")
    assert result["file_type"] == "image"
    preview = client.get(result["preview_url"])
    assert Image.open(io.BytesIO(preview.content)).size == (120, 60)
    submit(client, [result["upload_id"]])
    application.process_print_job(queue.job_ids[0])
    page = backend.printed[0][1].pages[0]
    assert page.mediabox.width > page.mediabox.height


@pytest.mark.parametrize(("extension", "source"), [
    ("txt", "# Test\n" + "line\n" * 80 + "caffè"),
    ("md", "# Test\n\n- **caffè**"),
    ("html", "<head><style>hidden</style></head><h1>Test</h1><p>caff&egrave;</p><script>hidden</script>"),
])
def test_text_formats(service, extension, source):
    client, backend, queue = service
    result = upload(client, f"notes.{extension}", source.encode(), "uploadnotes0001")
    assert result["file_type"] == "text"
    preview = client.get(result["preview_url"])
    assert preview.headers["content-type"].startswith("text/plain")
    assert preview.headers["x-content-type-options"] == "nosniff"
    submit(client, [result["upload_id"]])
    application.process_print_job(queue.job_ids[0])
    pages = backend.printed[0][1].pages
    text = "".join(page.extract_text() for page in pages)
    assert "Test" in text and "caffè" in text
    assert "hidden" not in text and "<h1>" not in text and "**" not in text
    if extension == "txt":
        assert len(pages) == 2 and "# Test" in text
    else:
        assert "#" not in text


@pytest.mark.parametrize("filename", ["share.txt", "upload"])
def test_direct_print_recognizes_pdf_by_header(service, filename):
    client, backend, queue = service
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    stream = io.BytesIO()
    writer.write(stream)
    response = client.post("/print", files={"file": (filename, stream.getvalue(), "text/plain")})
    assert response.status_code == 202, response.text
    (job_id,) = queue.job_ids
    job = application.jobs.get(job_id)
    assert job.stored_path.suffix == ".pdf"
    assert job.stored_path.read_bytes() == stream.getvalue()
    application.process_print_job(job_id)
    assert backend.printed[0][0] == ".pdf"


def test_direct_print_safari_pdf(service, monkeypatch):
    client, backend, queue = service
    monkeypatch.setattr(application, "FETCH_EMBEDDED_PDF", True)
    page = b'''<html><head><style>body { margin: 0; }</style></head>
        <body><embed name="plugin" src="https://example.org/doc?a=1&amp;b=2"
        type="application/pdf"><div><style>.hidden {display:none}</style></div></body></html>'''
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    stream = io.BytesIO()
    writer.write(stream)
    pdf = stream.getvalue()
    network = MagicMock()
    network.getaddrinfo.return_value = [(2, 1, 6, "", ("93.184.216.34", 443))]
    monkeypatch.setattr(embedded_document, "socket", network)
    raw = network.socket.return_value
    context = MagicMock()
    monkeypatch.setattr(embedded_document, "ssl", MagicMock(create_default_context=lambda: context))
    tls = context.wrap_socket.return_value
    tls.makefile.return_value = io.BytesIO(
        f"HTTP/1.1 200 OK\r\nContent-Length: {len(pdf)}\r\n\r\n".encode() + pdf
    )
    response = client.post("/print", files={"file": ("share.html", page, "text/html")})
    assert response.status_code == 202, response.text
    raw.connect.assert_called_once_with(("93.184.216.34", 443))
    context.wrap_socket.assert_called_once_with(raw, server_hostname="example.org")
    assert b"GET /doc?a=1&b=2 HTTP/1.1" in tls.sendall.call_args.args[0]
    (job_id,) = queue.job_ids
    assert application.jobs.get(job_id).stored_path.read_bytes() == pdf
    application.process_print_job(job_id)
    assert backend.printed[0][0] == ".pdf"


def test_direct_print_blocks_private_pdf_and_respects_disabled_fallback(service, monkeypatch):
    client, _, queue = service
    page = b'<embed type="application/pdf" src="https://127.0.0.1/doc">'
    files = {"file": ("share.html", page)}
    monkeypatch.setattr(application, "FETCH_EMBEDDED_PDF", True)
    assert client.post("/print", files=files).status_code == 400
    assert not queue.job_ids
    assert not list(application.UPLOAD_DIR.glob("*_share.pdf"))
    monkeypatch.setattr(application, "FETCH_EMBEDDED_PDF", False)
    assert client.post("/print", files=files).status_code == 202
    assert application.jobs.get(queue.job_ids[0]).stored_path.read_bytes() == page


def test_url_type_policy_only_affects_embedded_documents(service, monkeypatch):
    client, _, queue = service
    monkeypatch.setenv("WEBPRINTER_URL_ALLOWED_TYPES", "txt")
    monkeypatch.setattr(application, "URL_POLICY", embedded_document.URLPolicy.from_env())
    monkeypatch.setattr(application, "FETCH_EMBEDDED_PDF", True)
    request = MagicMock(return_value=None)
    monkeypatch.setattr(embedded_document, "_request", request)
    page = b'<embed type="image/png" src="https://example.org/doc">'
    assert client.post("/print", files={"file": ("share.html", page)}).status_code == 400
    request.assert_not_called()
    assert client.post("/print", files={"file": ("photo.png", png_bytes())}).status_code == 202
    assert len(queue.job_ids) == 1

    def fetch(url, extension, policy, destination):
        destination.write(b"Printed text")

    monkeypatch.setattr(embedded_document, "_request", fetch)
    page = b'<embed src="https://example.org/doc.txt?key=1">'
    assert client.post("/print", files={"file": ("share.html", page)}).status_code == 202
    job = application.jobs.get(queue.job_ids[-1])
    assert job.filename == "share.txt"
    assert job.stored_path.read_bytes() == b"Printed text"


def test_direct_print_image_options(service):
    client, backend, queue = service
    response = client.post(
        "/print",
        data={"printer": "TestPrinter", "copies": "2", "color_mode": "color",
              "duplex": "true", "image_mode": "fill"},
        files={"file": ("photo.png", png_bytes())},
    )
    assert response.status_code == 202, response.text
    (job_id,) = queue.job_ids
    assert application.jobs.get(job_id).image_mode == "fill"
    application.process_print_job(job_id)
    suffix, _, options = backend.printed[0]
    assert suffix == ".pdf"
    assert (options.copies, options.color, options.duplex) == (2, True, True)


@pytest.mark.parametrize("filename,content,options", [
    ("note.txt", b"hello", {"printer": "Unknown"}),
    ("note.txt", b"hello", {"copies": "0"}),
    ("note.txt", b"", {}),
    ("file.zip", b"unsupported", {}),
    ("bad.pdf", b"invalid", {}),
    ("locked.pdf", encrypted_pdf(), {}),
    ("locked.txt", encrypted_pdf(), {}),
])
def test_direct_print_rejects_invalid_input_without_leftovers(service, filename, content, options):
    client, _, queue = service
    response = client.post(
        "/print", data={"printer": "TestPrinter", **options}, files={"file": (filename, content)}
    )
    assert response.status_code == 400
    assert response.json()["detail"]
    assert not queue.job_ids
    assert client.get("/uploads").json()["files"] == []
    assert not list(application.UPLOAD_DIR.glob(f"*_{filename}"))


def test_direct_print_queue_failure_removes_file(service, monkeypatch):
    client, _, queue = service

    def reject(callback, job_id):
        raise RuntimeError("Queue closed")

    monkeypatch.setattr(queue, "submit", reject)
    response = client.post(
        "/print", data={"printer": "TestPrinter"}, files={"file": ("note.txt", b"hello")}
    )
    assert response.status_code == 503
    assert not list(application.UPLOAD_DIR.glob("*_note.txt"))


def test_direct_print_blocks_cross_site_form(service):
    client, _, queue = service
    response = client.post(
        "/print", data={"printer": "TestPrinter"}, files={"file": ("note.txt", b"hello")},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert response.status_code == 403
    assert not queue.job_ids


def test_direct_print_rejects_multiple_files(service):
    client, _, queue = service
    response = client.post(
        "/print", data={"printer": "TestPrinter"},
        files=[("file", ("a.txt", b"a")), ("file", ("b.txt", b"b"))],
    )
    assert response.status_code == 400
    assert not queue.job_ids


def test_batch_queues_each_file_with_shared_settings(service):
    client, backend, queue = service
    upload(client, "one.png", png_bytes(), "uploadtest00001")
    upload(client, "two.txt", b"hello", "uploadtest00002")

    response = submit(
        client,
        ["uploadtest00001", "uploadtest00002"],
        color_mode="color",
        copies="2",
        duplex="true",
        image_mode="fill",
    )

    assert response.status_code == 200
    assert response.headers["HX-Trigger"] == "print-batch-accepted"
    assert response.text.count('class="job-card') == 2
    assert len(queue.job_ids) == 2
    assert application.uploads.get("uploadtest00001") is None
    assert application.uploads.get("uploadtest00002") is None

    for job_id in queue.job_ids:
        job = application.jobs.get(job_id)
        assert job.copies == 2
        assert job.color_mode == "color"
        assert job.duplex is True
        assert job.image_mode == "fill"
        application.process_print_job(job_id)
        assert application.jobs.get(job_id).status == "completed"

    assert backend.printed[0][0] == ".pdf"
    assert backend.printed[0][1] is not None
    assert backend.printed[1][0] == ".pdf"
    assert backend.printed[1][1].pages[0].extract_text().strip() == "hello"
    assert all(options.copies == 2 for _, _, options in backend.printed)


def test_wrong_pdf_password_preserves_all_staged_files(service):
    client, _, queue = service
    upload(client, "secret.pdf", encrypted_pdf(), "uploadtest00003")
    upload(client, "ordinary.txt", b"hello", "uploadtest00004")

    response = submit(
        client,
        ["uploadtest00003", "uploadtest00004"],
        pdf_passwords=json.dumps({"uploadtest00003": "incorrect"}),
    )

    assert response.status_code == 200
    assert "HX-Trigger" not in response.headers
    assert "Password PDF non valida" in response.text
    assert not queue.job_ids
    assert application.uploads.get("uploadtest00003").completed
    assert application.uploads.get("uploadtest00004").completed


def test_batch_rejects_duplicate_or_invalid_layout(service):
    client, _, queue = service
    upload(client, "one.txt", b"hello", "uploadtest00005")
    assert "duplicati" in submit(client, ["uploadtest00005"] * 2).text
    assert "Modalita" in submit(client, ["uploadtest00005"], image_mode="invalid").text
    assert application.uploads.get("uploadtest00005").completed
    assert not queue.job_ids


def test_accepted_encrypted_pdf_is_printable(service):
    client, backend, queue = service
    upload(client, "secure.pdf", encrypted_pdf(), "uploadtest00006")
    response = submit(
        client,
        ["uploadtest00006"],
        pdf_passwords=json.dumps({"uploadtest00006": "correct"}),
    )
    assert response.headers["HX-Trigger"] == "print-batch-accepted"
    application.process_print_job(queue.job_ids[0])
    assert backend.printed[0][1].is_encrypted is False


def test_image_layout_fit_and_fill(tmp_path):
    image_path = tmp_path / "wide.png"
    Image.new("RGB", (800, 200), "blue").save(image_path)
    fit = prepare_image_pdf(image_path, "fit")
    fill = prepare_image_pdf(image_path, "fill")
    try:
        fit_page = PdfReader(fit).pages[0]
        fill_page = PdfReader(fill).pages[0]
        assert float(fit_page.mediabox.width) > float(fit_page.mediabox.height)
        assert abs(float(fill_page.mediabox.width) - float(fit_page.mediabox.width)) < 1
        assert b"W*" not in fit_page.get_contents().get_data()
        assert b"W*" in fill_page.get_contents().get_data()
    finally:
        fit.unlink()
        fill.unlink()


def test_multiframe_tiff_and_gif(tmp_path):
    first = Image.new("RGB", (40, 60), "red")
    second = Image.new("RGB", (40, 60), "blue")
    tiff = tmp_path / "pages.tiff"
    gif = tmp_path / "animated.gif"
    first.save(tiff, save_all=True, append_images=[second])
    first.save(gif, save_all=True, append_images=[second], duration=100)
    for file, expected_pages in [(tiff, 2), (gif, 1)]:
        output = prepare_image_pdf(file)
        try:
            assert len(PdfReader(output).pages) == expected_pages
        finally:
            output.unlink()


def test_rejects_unknown_image_layout(tmp_path):
    with pytest.raises(PrintBackendError):
        prepare_image_pdf(tmp_path / "unused.png", "stretch")


def test_chunked_upload_preview_and_deletion(service):
    client, _, _ = service
    upload_id = "uploadchunk00001"
    payload = {
        "upload_id": upload_id,
        "total_chunks": "2",
        "original_name": "notes.txt",
        "mime_type": "text/plain",
    }
    first = client.post(
        "/uploads/chunk",
        data={**payload, "chunk_index": "0"},
        files={"chunk": ("notes.txt", b"hello ")},
    )
    assert first.status_code == 200
    assert first.json()["completed"] is False

    out_of_order = client.post(
        "/uploads/chunk",
        data={**payload, "chunk_index": "2"},
        files={"chunk": ("notes.txt", b"ignored")},
    )
    assert out_of_order.status_code == 409

    final = client.post(
        "/uploads/chunk",
        data={**payload, "chunk_index": "1"},
        files={"chunk": ("notes.txt", b"world")},
    )
    assert final.status_code == 200
    assert final.json()["completed"] is True
    preview = client.get(final.json()["preview_url"])
    assert preview.status_code == 200
    assert preview.content == b"hello world"

    entry = application.uploads.get(upload_id)
    assert entry.stored_path.exists()
    deleted = client.delete(f"/uploads/{upload_id}")
    assert deleted.status_code == 200
    assert not entry.stored_path.exists()
    assert client.get(final.json()["preview_url"]).status_code == 404


def test_missing_batch_file_preserves_remaining_uploads(service):
    client, _, queue = service
    upload(client, "keep.txt", b"keep", "uploadbatch00001")
    upload(client, "remove.txt", b"remove", "uploadbatch00002")
    assert client.delete("/uploads/uploadbatch00002").status_code == 200

    response = submit(client, ["uploadbatch00001", "uploadbatch00002"])

    assert response.status_code == 200
    assert "HX-Trigger" not in response.headers
    assert not queue.job_ids
    assert application.uploads.get("uploadbatch00001").completed
    assert application.uploads.get("uploadbatch00001").stored_path.exists()


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"copies": "0"}, "copie"),
        ({"color_mode": "unexpected"}, "colore"),
        ({"pdf_passwords": "not-json"}, "Expecting value"),
    ],
)
def test_invalid_batch_options_preserve_uploads(service, options, message):
    client, _, queue = service
    upload(client, "keep.txt", b"hello", "uploadoption00001")

    response = submit(client, ["uploadoption00001"], **options)

    assert response.status_code == 200
    assert message.lower() in response.text.lower()
    assert "HX-Trigger" not in response.headers
    assert not queue.job_ids
    assert application.uploads.get("uploadoption00001").completed


def test_batch_limit_prevents_queueing(service):
    client, _, queue = service
    response = submit(client, [f"uploadlimit{i:05d}" for i in range(51)])

    assert response.status_code == 200
    assert "50 file" in response.text
    assert not queue.job_ids


def test_failed_print_cleans_source_and_generated_pdf(service, monkeypatch):
    client, backend, queue = service
    upload(client, "photo.png", png_bytes(), "uploaderror00001")
    response = submit(client, ["uploaderror00001"])
    assert response.headers["HX-Trigger"] == "print-batch-accepted"
    job = application.jobs.get(queue.job_ids[0])
    assert job.image_mode == "fit"
    source = job.stored_path

    generated = []
    actual_prepare = application.prepare_image_pdf

    def track_pdf(file_path, mode):
        result = actual_prepare(file_path, mode)
        generated.append(result)
        return result

    def fail_print(file_path, options, progress):
        raise PrintBackendError("Simulated spooler error")

    monkeypatch.setattr(application, "prepare_image_pdf", track_pdf)
    monkeypatch.setattr(backend, "print_file", fail_print)

    application.process_print_job(job.id)

    result = application.jobs.get(job.id)
    assert result.status == "failed"
    assert "Simulated spooler error" in result.error
    assert not source.exists()
    assert len(generated) == 1
    assert not generated[0].exists()


def test_corrupt_image_fails_safely_without_temporary_files(service, monkeypatch):
    client, backend, queue = service
    upload(client, "broken.png", b"invalid image data", "uploadbroken0001")
    response = submit(client, ["uploadbroken0001"])
    assert response.headers["HX-Trigger"] == "print-batch-accepted"
    job = application.jobs.get(queue.job_ids[0])
    source = job.stored_path

    application.process_print_job(job.id)

    assert application.jobs.get(job.id).status == "failed"
    assert not source.exists()
    assert not backend.printed


@pytest.mark.parametrize("lpadmin_exit", [0, 1])
def test_entrypoint_starts_web_app_after_printer_setup(tmp_path, lpadmin_exit):
    """Printer configuration errors must not trigger a container restart loop."""
    commands = {
        "mkdir": "exit 0",
        "cupsd": "exit 0",
        "lpstat": f'if [ "$1" = "-r" ]; then exit 0; fi\nexit {lpadmin_exit}',
        "lpadmin": f'echo "lpadmin: Success" >&2\nexit {lpadmin_exit}',
        "cupsenable": "exit 0",
        "cupsaccept": "exit 0",
        "lpoptions": "exit 0",
        "uvicorn": 'echo "UVICORN_MOCK_STARTED $*"',
    }
    for name, body in commands.items():
        executable = tmp_path / name
        executable.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        executable.chmod(0o755)

    environment = os.environ.copy()
    environment.update(
        {
            "PATH": f"{tmp_path}:{environment['PATH']}",
            "PRINTER_NAME": "TestPrinter",
            "PRINTER_ADDRESS": "ipp://127.0.0.1/ipp/print",
            "APP_HOST": "127.0.0.1",
            "APP_PORT": "8080",
            "WEBPRINTER_PRINTER_STATUS_FILE": str(tmp_path / "printer-error"),
            "WEBPRINTER_RETRY_INTERVAL": "0",
        }
    )
    script = Path(__file__).resolve().parents[1] / "docker" / "entrypoint.sh"
    result = subprocess.run(
        ["sh", str(script)],
        capture_output=True,
        text=True,
        env=environment,
        timeout=10,
        check=False,
    )

    assert result.returncode == 0
    assert "UVICORN_MOCK_STARTED app:app --host 127.0.0.1 --port 8080" in result.stdout
    status_file = tmp_path / "printer-error"
    if lpadmin_exit:
        assert "Printer setup failed (exit code 1)" in result.stderr
        assert status_file.exists()
        assert "lpadmin: Success" in status_file.read_text(encoding="utf-8")
    else:
        assert "CUPS printer 'TestPrinter' configured." in result.stdout
        assert not status_file.exists()


def test_printer_monitor_reports_configuration_failure_and_recovers(
    service, monkeypatch, tmp_path
):
    client, backend, _ = service
    status_file = tmp_path / "printer-error"
    status_file.write_text(
        "Printer setup failed (exit code 1). Check power and IPP address.",
        encoding="utf-8",
    )
    monkeypatch.setattr(application, "PRINTER_STATUS_FILE", status_file)
    monkeypatch.setenv("PRINTER_NAME", "TestPrinter")
    monkeypatch.setattr(backend, "default_printer", lambda: None, raising=False)
    monkeypatch.setattr(backend, "list_printers", lambda: [])

    unavailable = client.get("/printer-status")
    assert unavailable.status_code == 200
    assert "Printer setup failed (exit code 1)" in unavailable.text

    status_file.unlink()
    monkeypatch.setattr(
        backend,
        "get_status",
        lambda name: application.PrinterStatusSnapshot(
            printer=name,
            state="idle",
            message="Printer is ready.",
            enabled=True,
            accepting_jobs=True,
            queue_length=0,
            device_uri="ipp://127.0.0.1/ipp/print",
            reasons=[],
            toner_levels=[],
        ),
        raising=False,
    )
    recovered = client.get("/printer-status")
    assert recovered.status_code == 200
    assert "Printer is ready." in recovered.text
    assert "Printer setup failed" not in recovered.text


def test_printer_monitor_escapes_error_output(service, monkeypatch, tmp_path):
    client, _, _ = service
    status_file = tmp_path / "printer-error"
    status_file.write_text("<script>alert(1)</script>", encoding="utf-8")
    monkeypatch.setattr(application, "PRINTER_STATUS_FILE", status_file)
    monkeypatch.setenv("PRINTER_NAME", "TestPrinter")

    response = client.get("/printer-status?printer=TestPrinter")

    assert response.status_code == 200
    assert "<script>" not in response.text
    assert "&lt;script&gt;" in response.text


@pytest.mark.parametrize("name", ["share.txt", "share.html", "share.htm"])
def test_safari_image_dry_run(service, monkeypatch, tmp_path, name):
    client, backend, queue = service
    monkeypatch.setattr(application, "DRY_RUN_DIR", tmp_path)
    url = "https://example.org/a.png?x=3"

    def fetch(target, extension, policy, destination):
        assert (target, extension) == (url, "png")
        destination.write(png_bytes())

    monkeypatch.setattr(embedded_document, "_request", fetch)
    content = url if name.endswith(".txt") else f"<p>{url}</p>"
    response = client.post("/print", data={"dry_run": "true"}, files={"file": (name, content)})
    assert response.status_code == 409
    assert response.json()["status"] == "dry_run"
    job = application.jobs.get(response.json()["job_id"])
    output = tmp_path / f"{job.id}.pdf"
    assert job.filename == "share.png" and not job.stored_path.exists()
    assert str(output) in response.json()["detail"]
    assert PdfReader(output).pages[0].images
    assert not backend.printed and not queue.job_ids


def test_url_only_normal_print_and_disabled_download(service, monkeypatch):
    client, backend, queue = service
    files = {"file": ("note.txt", b"https://example.org/doc.txt")}
    def download(url, extension, policy, destination):
        destination.write(b"hello")

    fetch = MagicMock(side_effect=download)
    monkeypatch.setattr(embedded_document, "_request", fetch)
    assert client.post("/print", files=files).status_code == 202
    application.process_print_job(queue.job_ids[0])
    assert "hello" in backend.printed[0][1].pages[0].extract_text()
    monkeypatch.setattr(application, "FETCH_EMBEDDED_PDF", False)
    assert client.post("/print", files=files).status_code == 202
    assert application.jobs.get(queue.job_ids[1]).stored_path.read_bytes() == files["file"][1]
    fetch.assert_called_once()


def test_url_only_rejected_download(service, monkeypatch):
    client, backend, queue = service
    fetch = MagicMock(side_effect=ValueError("Invalid response"))
    monkeypatch.setattr(embedded_document, "_request", fetch)
    result = client.post("/print", files={"file": ("share.txt", b"https://example.org/a.jpg")})
    assert result.status_code == 400
    assert not backend.printed and not queue.job_ids


def test_web_dry_run(service, monkeypatch, tmp_path):
    client, backend, queue = service
    monkeypatch.setattr(application, "DRY_RUN_DIR", tmp_path)
    upload(client, "note.txt", b"sample", "dryrun0001")
    submit(client, ["dryrun0001"], dry_run="true")
    job_id = queue.job_ids[0]
    application.process_print_job(job_id)
    assert not backend.printed
    assert "sample" in PdfReader(tmp_path / f"{job_id}.pdf").pages[0].extract_text()
    assert "Simulazione" in client.get(f"/jobs/{job_id}").text


def test_dry_run_write_failure(service, monkeypatch, tmp_path):
    client, backend, queue = service
    monkeypatch.setattr(application, "DRY_RUN_DIR", tmp_path / "missing")
    result = client.post("/print", data={"dry_run": "1"}, files={"file": ("note.txt", b"hello")})
    assert result.status_code == 500
    assert not backend.printed and not queue.job_ids


def test_dry_run_original_pdf(service, monkeypatch, tmp_path):
    client, backend, queue = service
    monkeypatch.setattr(application, "DRY_RUN_DIR", tmp_path)
    stream = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=200)
    writer.write(stream)
    result = client.post("/print", data={"dryrun": "true"}, files={"file": ("sample.pdf", stream.getvalue())})
    assert result.status_code == 409
    assert (tmp_path / f"{result.json()['job_id']}.pdf").read_bytes() == stream.getvalue()
    assert not backend.printed and not queue.job_ids


@pytest.mark.parametrize("query", ["dry_run=true", "dryrun=1"])
def test_web_mode_is_page_local(service, monkeypatch, query):
    client, _, _ = service
    monkeypatch.setattr(application, "API_KEY", "never-render-this")
    monkeypatch.setattr(application.printer_backend, "default_printer", lambda: "TestPrinter", raising=False)
    page = client.get("/?" + query).text
    assert "Simulazione attiva" in page and "Simula stampa" in page
    assert 'name="dry_run" value="true"' in page
    assert "never-render-this" not in page
    normal = client.get("/").text
    assert "Simulazione attiva" not in normal
    assert 'name="dry_run" value="false"' in normal
    assert client.get("/?dry_run=invalid").status_code == 422


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
@pytest.mark.parametrize("mode", ["true", "false"])
def test_print_requires_configured_key_before_processing(service, monkeypatch, headers, mode):
    client, backend, queue = service
    monkeypatch.setattr(application, "API_KEY", "expected-key")
    stage = MagicMock()
    monkeypatch.setattr(application, "_stage_document", stage)
    result = client.post("/print", headers=headers, data={"dry_run": mode},
                         files={"file": ("sample.txt", b"hello")})
    assert result.status_code == 401
    stage.assert_not_called()
    assert not backend.printed and not queue.job_ids


def test_key_and_logging_are_scoped_to_single_upload(service, monkeypatch, tmp_path, caplog):
    client, backend, queue = service
    monkeypatch.setattr(application, "API_KEY", "test-secret")
    monkeypatch.setattr(application, "DEBUG_UPLOADS", False)
    monkeypatch.setattr(application, "DRY_RUN_DIR", tmp_path)
    monkeypatch.setattr(application.logger, "propagate", True)
    headers = {"x-api-key": "test-secret"}
    simulated = client.post("/print", headers=headers, data={"dry_run": "true"},
                            files={"file": ("test.txt", b"dry content")})
    assert simulated.status_code == 409
    assert "dry content" in caplog.text and "Rendering text" in caplog.text
    assert "saved=" in caplog.text and "test-secret" not in caplog.text
    caplog.clear()
    real = client.post("/print", headers=headers, files={"file": ("test.txt", b"real content")})
    assert real.status_code == 202
    application.process_print_job(queue.job_ids[0])
    assert len(backend.printed) == 1
    assert "real content" not in caplog.text and "Rendering text" not in caplog.text


def test_web_worker_keeps_mode_for_each_job(service, monkeypatch, tmp_path, caplog):
    client, backend, queue = service
    monkeypatch.setattr(application, "API_KEY", "only-for-direct-print")
    monkeypatch.setattr(application, "DEBUG_UPLOADS", False)
    monkeypatch.setattr(application, "DRY_RUN_DIR", tmp_path)
    monkeypatch.setattr(application.logger, "propagate", True)
    for identifier, flag in [("simulation1", "true"), ("normal001", "false")]:
        upload(client, "note.txt", b"sample", identifier)
        submit(client, [identifier], dry_run=flag)
    dry, real = queue.job_ids
    application.process_print_job(dry)
    application.process_print_job(real)
    assert (tmp_path / f"{dry}.pdf").exists()
    assert not (tmp_path / f"{real}.pdf").exists()
    assert len(backend.printed) == 1
    assert f"Rendering text job={dry}" in caplog.text
    assert f"Rendering text job={real}" not in caplog.text
    assert not application.dry_run_logging.get()


def test_invalid_dry_run_never_prints(service):
    client, backend, queue = service
    response = client.post("/print", data={"dry_run": "typo"}, files={"file": ("x.txt", b"x")})
    assert response.status_code == 422
    assert not backend.printed and not queue.job_ids


def test_rejected_dry_run_logs_details_without_leaking_mode(service, monkeypatch, caplog):
    client, backend, queue = service
    monkeypatch.setattr(application, "DEBUG_UPLOADS", False)
    monkeypatch.setattr(application.logger, "propagate", True)
    files = {"file": ("sample.txt", b"http://example.org/a.png")}
    assert client.post("/print", data={"dry_run": "true"}, files=files).status_code == 400
    assert "downloading png" in caplog.text and "rejected" in caplog.text
    caplog.clear()
    assert client.post("/print", files=files).status_code == 400
    assert "downloading png" not in caplog.text and "rejected" not in caplog.text
    assert not backend.printed and not queue.job_ids
