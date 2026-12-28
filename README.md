# WebPrinter

English | [Italiano](README-it.md)

A Python web application built with FastAPI for uploading documents and sending them to printers configured on the server. The interface, currently in Italian, uses HTML, AlpineJS, and HTMX.

> **[1.4.8 upgrade](docs/releases/v1.4.8.md)**
>
> WebPrinter ignores `WEBPRINTER_DRY_RUN`. Before testing, add `dry_run=true` to the `POST /print` form or open `/?dry_run=true` in the browser. Omitting the parameter sends the document to the printer.

## Features

- Direct iOS printing with an optional API key and per-request dry runs.
- Upload multiple files concurrently (up to three at a time) in chunks, with overall progress and independent removal or preview. A batch supports up to 50 staged files.
- Accepted formats: `.pdf`, `.txt`, `.md`, `.html`, `.htm`, `.png`, `.jpg`, `.jpeg`, `.gif`, `.bmp`, `.tif`, `.tiff`, `.webp`, `.heic`, `.heif`.
- Expandable, resizable post-upload preview for images, PDFs, and text; rendering depends on browser support.
- Delete an uploaded file before submitting it for printing.
- Select a printer when more than one is available.
- Print options: black and white (default) or color, 1–99 copies (default: 1), and long-edge duplex printing (off by default).
- Encrypted PDF detection and a separate password field for each protected document.
- Shared print settings for all files in a batch. Images support **Fit** (default, retain the entire image) and **Fill** (center crop).
- Background processing with status, progress, error details, and a CUPS queue ID when available.
- Printer monitor showing status, queued job count, alerts, and toner levels when available.

## Requirements

- Python 3.14 or later and `uv` for local execution.
- A configured printing backend:
  - **Linux/macOS:** CUPS with `lp` and `lpstat` available in `PATH` and at least one configured printer. Toner reporting also requires `ipptool`, the standard CUPS `get-printer-attributes.test` file, and a printer exposing consumable attributes over IPP.
  - **Windows:** a printer configured in the system, PowerShell with printer management commands, and SumatraPDF. The executable is searched for in standard installation locations or at the path specified by `SUMATRA_PDF_PATH`.
- A JavaScript-enabled browser with access to `unpkg.com`: AlpineJS and HTMX are loaded from a CDN.

The CUPS backend takes precedence when both `lp` and `lpstat` are available. Both backends receive A4 PDFs for images and UTF-8 text files. Markdown and HTML previews show the source. Printing preserves basic structure (headings, paragraphs, lists and code blocks) but ignores CSS, scripts and external resources. Toner levels are not available with the Windows backend.

## Run locally

From the project directory:

```bash
uv sync
uv run uvicorn app:app --reload
```

Open <http://127.0.0.1:8000>. `--reload` is intended for development; restarts reset in-memory state.

Start the server using `app:app`: `main.py` is only a demonstration script and does not start the website. The `.env` file is used by Docker Compose and is not loaded automatically when running locally; set any variables, such as `SUMATRA_PDF_PATH`, in the process environment.

## Run with Docker and CUPS

The ready-to-use image is published on [GitHub Container Registry](https://github.com/erathaowl/WebPrinter/pkgs/container/webprinter):

```bash
docker pull ghcr.io/erathaowl/webprinter:latest
```

Images support `linux/amd64` and `linux/arm64`. Pin `ghcr.io/erathaowl/webprinter:1.4.8` to select this release. The release also publishes `v1.4.8` and updates `latest`. Branch builds can publish `sha-<commit>` tags. The container requires a reachable IPP printer compatible with the CUPS `everywhere` driverless model.

### Docker Compose (recommended)

You need Docker with the Compose plugin.

1. Clone the repository and prepare the configuration:

   ```bash
   git clone https://github.com/erathaowl/WebPrinter.git
   cd WebPrinter
   cp .env.example .env
   ```

   For an installation without Git, download only [`compose.yml`](compose.yml) and [`.env.example`](.env.example) into the same directory, then copy `.env.example` to `.env`.
2. Configure the variables:

   | Variable | Description |
   | --- | --- |
   | `WEBPRINTER_IMAGE_TAG` | Published image tag (default: `latest`); use `1.4.8` or a published SHA tag to select a build. |
   | `PRINTER_NAME` | Name of the CUPS queue to create, such as `Office_IPP` (required). |
   | `PRINTER_ADDRESS` | Printer URI, such as `ipp://192.168.1.50/ipp/print` (required). |
   | `APP_PORT` | HTTP port published on the host (default: `8000`). |
   | `WEBPRINTER_API_KEY` | Value expected in the `X-API-Key` header for `POST /print`. Empty by default. |
   | `WEBPRINTER_DEBUG` | Enable detailed logging for real jobs as well. Defaults to `false`. |
   | `WEBPRINTER_UPLOAD_TTL_MINUTES` | Minutes before unused uploads expire (default: `60`). |
   | `WEBPRINTER_ARCHIVE_MODE` | `disabled` (default), `opt_in`, `opt_out`, `always`. |
   | `WEBPRINTER_ARCHIVE_DIR` | Permanent archive directory (default: `/app/data/archive`). |
   | `WEBPRINTER_ARCHIVE_EXPIRED_UPLOADS` | Preserve completed expired uploads in `opt_out` and `always` (default: `false`). |
   | `WEBPRINTER_ARCHIVE_PDF_PASSWORDS` | Store supplied PDF passwords as plaintext in reports (default: `false`). |

3. Pull the published image and start the service:

   ```bash
   docker compose pull
   docker compose up -d
   ```

The supplied [`compose.yml`](compose.yml) uses the GHCR image and persists data in a named volume. Open <http://localhost:8000> or use the Docker host's address and configured port.

To update or switch versions, set `WEBPRINTER_IMAGE_TAG` in `.env`, then run:

```bash
docker compose pull
docker compose up -d
docker compose logs -f webprinter
```

Starting with 1.4.7, the startup log (for example `WebPrinter v1.4.8 starting`), footer and `info.version` in `/openapi.json` use the version from `pyproject.toml`. Installed wheels read their package metadata. Git tags and `WEBPRINTER_VERSION` cannot override it. Publication stops if the release tag differs from the project version. Check the running container directly with `docker compose exec webprinter curl -fsS http://127.0.0.1:8000/ | grep GitHub`.

Stop the service with `docker compose down`. The named volume is retained; `docker compose down -v` deletes it and its stored data.

To build locally from a cloned repository, comment out `image:`, uncomment the `build:` section and run `docker compose up -d --build`.

### Docker CLI

Alternatively, start the published image without Compose:

```bash
# Optional: export WEBPRINTER_API_KEY in the shell before starting Docker.
docker run -d \
  --name webprinter \
  --restart unless-stopped \
  -p 8000:8000 \
  -e PRINTER_NAME=Office_IPP \
  -e PRINTER_ADDRESS=ipp://192.168.1.50/ipp/print \
  -e WEBPRINTER_API_KEY \
  -e WEBPRINTER_DATA_DIR=/app/data \
  -v webprinter_data:/app/data \
  ghcr.io/erathaowl/webprinter:latest
```

Replace the example printer name and URI with your values. For Docker CLI, change `-p 8000:8000` if a different host port is needed.

Open <http://localhost:8000>, or use the configured host port.

The container installs CUPS tools and filters, starts `cupsd`, waits for it to become ready, and configures the printer with:

```bash
lpadmin -E -p "$PRINTER_NAME" -v "$PRINTER_ADDRESS" -m everywhere
```

It then attempts to enable the queue, accept jobs, and set it as the default, and starts Uvicorn on `0.0.0.0:8000`. In the current Compose configuration, `APP_PORT` in `.env` only changes the host port: the internal port remains `8000`. The named volume persists SQLite, uploads and archives stored under `/app/data` (Compose normally prefixes the volume name with the project name). Deploy WebPrinter on a trusted network. CUPS configuration is not persisted.

## Usage

1. Select one or more files and click **Carica file sul server** (upload files).
2. Check the previews and remove individual files if needed. You can add further files to the batch.
3. Enter a password for each encrypted PDF.
4. Choose a printer and shared print settings, including **Adatta / Riempi** for images, and submit the batch.
5. Follow each document's separate print job in the status panel.

Job status refreshes every **2 seconds** until completion or failure. The monitor loads when the page opens and when the printer changes, then refreshes every **30 seconds**; the button beside the last-update timestamp toggles automatic refresh off or on.

### Print from the iOS Share Sheet

#### 1. Create the shortcut

1. Open **Shortcuts** → **+** and name the shortcut **Print with WebPrinter**.
2. In **Details**, enable **Show in Share Sheet**.
3. Select **Files**, **PDFs**, and **Images** as input types.

#### 2. Add the actions in order

1. **URL** → `http://192.168.1.50:8000/print`. Replace the IP address and port with those of the server on your trusted network. Keep `/print`.
2. **Get Contents of URL** → select the URL from the previous step.
   - **Method:** `POST`
   - **Request Body:** **Form**
   - **Add New Field:** add `file` and, if needed, `printer` as shown below.
   - For the first test, add the text field `dry_run` with value `true`. If a key is required, use HTTPS and add `X-API-Key` under **Headers** only on the request to WebPrinter.
3. **Show Result** → select the response from **Get Contents of URL**.

| Field | Type | Value | Required or default |
| --- | --- | --- | --- |
| `file` | File | Select the **Shortcut Input** variable | Required |
| `printer` | Text | Exact printer name shown in WebPrinter | Optional only when exactly one printer is registered; it is selected automatically |
| `copies` | Text | `1` to `99` | `1` |
| `color_mode` | Text | `bw` (black and white) or `color` | `bw` |
| `duplex` | Text | `true` (double-sided) or `false` (single-sided) | `false` |
| `image_mode` | Text | `fit` (entire image) or `fill` (center crop) | `fit` |
| `dry_run` | Text | `true` to simulate this submission only | `false` |

#### 3. Verify and print

A successful simulation returns HTTP 409 with `status: dry_run`. To print, remove the `dry_run` field or set it to `false`.

Select **one file** or photo, including HEIC, then tap **Share → Print with WebPrinter**. A `queued` response means the server has queued the document, not that printing has finished.

The shortcut uses the server’s default archive setting. For password-protected PDFs, use the web interface.

#### PDFs open in Safari

Safari may share the HTML viewer instead of the PDF. For direct PDF links, create a variant of the shortcut above:

1. Duplicate the shortcut, name it **Print PDF from Safari**, and accept only **URLs** as input. In Safari, share the PDF **link**, not a copy of the web page.
2. Before the WebPrinter URL, add **Get Contents of URL** with **Shortcut Input** as the URL and method **GET**. Save the result with **Set Variable** → `Document`.
3. For the first run, add **Quick Look** for `Document` and verify that it is the PDF, not a login page. If authentication is required, save the PDF to Files and use the original shortcut.
4. Keep the server URL and the second **Get Contents of URL** action (`POST`, **Form**). Set the **File** field `file` to `Document`, not **Shortcut Input** or the URL. Show the **POST** result.

### Optional API key

To require a key on `POST /print`, set `WEBPRINTER_API_KEY` in `.env`. With custom Compose files, add `WEBPRINTER_API_KEY: "${WEBPRINTER_API_KEY:-}"` under `services.webprinter.environment` and recreate the container. An empty or unset variable leaves the endpoint accessible without a key.

In Shortcuts, open **Get Contents of URL → Headers** and set `X-API-Key` to the server's configured value. Use HTTPS. When configured, a missing or incorrect key returns HTTP 401 even for dry runs. The key protects only `/print`. Restrict access to the service since the web UI, `/jobs` and uploads remain accessible over the network.

### Dry runs for iOS and web printing

In version 1.4.8 remove `WEBPRINTER_DRY_RUN` from Compose. The old variable is ignored. Omitting the simulation parameter enables physical printing.

- On iOS add the text field `dry_run` with value `true` to the multipart form for `POST /print`. It applies to that request only.
- Open `/?dry_run=true` to see the warning and **Simula stampa** button. All files submitted from this page are simulated. Open `/` for regular printing, even in a different tab.
- Both accept `dryrun=1` as an alias.

Example with the key configured in your shell and on the server.

```sh
curl -i -H "X-API-Key: $WEBPRINTER_API_KEY" -F dry_run=true -F file=@sample.pdf https://printer.example.org/print
docker compose logs -f webprinter
```

Dry runs require a configured printer and save the prepared PDF in `/tmp/webprinter-dry-run-<id>/<job_id>.pdf`. Simulated jobs always produce detailed logs, even with `WEBPRINTER_DEBUG=false`. Other jobs follow the global debug setting.

`POST /print` waits for the file and returns **HTTP 409** with `status: dry_run`, `job_id` and the path in `detail`. Shortcuts may report this as an HTTP error. Rendering or write failures return 500. Validation and download errors retain their usual responses. Normal printing returns 202 with status `queued`. The web UI displays “Simulazione” and enabled archive reports record `dry_run`.

Copy the PDF using the logged path, for example `docker cp webprinter:/tmp/webprinter-dry-run-ABC/123.pdf ./test.pdf`. Files accumulate until manually removed or the container is recreated. Protect the PDFs, including decrypted documents, and the logs, which may contain private URLs and the first 8 KiB of uploaded text. Separately configured archives retain their own storage policy.

### Downloading documents by URL

Safari can send a multipart `file` to `POST /print` as TXT, HTML or HTM whose only visible text is an HTTP(S) URL such as `https://example.org/photo.jpg?size=large`. WebPrinter identifies the format from the path extension, ignoring query and fragment for detection. An HTML link with visible text matching its `href` also works. Additional text, multiple links and missing or unknown extensions keep ordinary text printing. A blocked supported format or failed download returns 400 without printing the link. This feature applies only to `/print`.

When `POST /print` receives an HTML file without visible text and with a single `<embed type="application/pdf" src="https://…">`, WebPrinter can download the document before queueing it. The format comes from `type` or, if missing or `application/octet-stream`, the URL path extension. Links need no file extension when `type` is provided. There is no separate `url` field. Regular HTML still prints as text, and links inside a downloaded document are not followed.

Set these variables in `.env`, then recreate the container with `docker compose up -d --force-recreate webprinter`. These rules apply only to server-side downloads, not direct uploads, including files downloaded by the iOS shortcut.

| Variable | Default | Effect |
| --- | --- | --- |
| `WEBPRINTER_FETCH_EMBEDDED_PDF` | `true` | Enables the fallback for all allowed formats. With `false`, the file is treated as ordinary text. |
| `WEBPRINTER_URL_ALLOWED_TYPES` | `*` | All printable formats or a comma-separated list such as `pdf,jpg,png`. |
| `WEBPRINTER_URL_HTTPS_ONLY` | `true` | Set to `false` to also allow unencrypted HTTP. |
| `WEBPRINTER_URL_STANDARD_PORTS_ONLY` | `true` | Restricts HTTPS to port 443 and HTTP to 80. `false` allows custom ports. |
| `WEBPRINTER_URL_IPV4_ONLY` | `true` | Set to `false` to also allow IPv6. |
| `WEBPRINTER_URL_PUBLIC_ONLY` | `true` | Set to `false` to also allow private IPv4 networks (RFC 1918) and IPv6 ULA. Loopback, link-local and multicast remain blocked. |
| `WEBPRINTER_URL_MAX_REDIRECTS` | `0` | Maximum redirects. `0` blocks redirects. Each destination is checked again. |
| `WEBPRINTER_URL_MAX_MIB` | `25` | Maximum download size in MiB. |
| `WEBPRINTER_URL_MAX_VIEWER_KIB` | `64` | Maximum TXT or HTML size for URL detection in KiB. Larger files are treated as ordinary text. |
| `WEBPRINTER_URL_SOCKET_TIMEOUT` | `10` | Seconds to wait for connection and socket operations. |
| `WEBPRINTER_URL_DOWNLOAD_TIMEOUT` | `30` | Seconds to read the response body, checked after each chunk. |
| `WEBPRINTER_URL_VALIDATE_CONTENT` | `true` | Checks PDF signatures, image formats and UTF-8 text. `false` skips only these additional checks, not the type list or normal pre-print PDF checks. |

Supported formats: `pdf`, `txt`, `md`, `html`/`htm`, `png`, `jpg`/`jpeg`, `gif`, `bmp`, `tif`/`tiff`, `webp`, `heic`, `heif`. Leading dots and corresponding MIME types are also accepted. Example: `WEBPRINTER_URL_ALLOWED_TYPES=pdf,image/png` allows only PDFs and PNGs. An empty list or unknown format prevents startup. Use positive integers for sizes and timeouts and non-negative integers for redirects. A blocked type or failed download returns HTTP 400 without queueing the job.

**Security:** enable downloads only on trusted networks. Allowing private networks lets clients initiate requests from the server to internal services. Safari cookies are not forwarded, URLs containing credentials are rejected and HTTPS certificate verification stays enabled. Even with `WEBPRINTER_DEBUG=false`, dry runs can write private URLs to logs.

## Permanent job archives

Permanent archiving is disabled by default. `WEBPRINTER_ARCHIVE_MODE` controls how it works:

- `disabled`: no archive, no UI control.
- `opt_in`: unchecked checkbox; the user can preserve the batch.
- `opt_out`: checked checkbox; the user can decline archiving.
- `always`: every submitted batch is archived with no UI control.

Each batch creates `jobs/YYYYMMDDTHHMMSSZ_<batch-uuid>/` with original documents in `files/` and `report.json` (timestamps, hashed session ID, client IP, printer, common settings, file SHA-256 values, and each document's outcome). Reports are updated after each job; `submitted` means accepted by the spooler rather than physically printed. Incomplete archives are marked `interrupted` on startup after a restart.

When `WEBPRINTER_ARCHIVE_EXPIRED_UPLOADS=true` in `opt_out` or `always`, completed unused uploads are retained under `expired/` instead of being deleted at timeout. Incomplete uploads are deleted normally. This expiry policy is independent of the user's print-job checkbox.

**Privacy:** setting `WEBPRINTER_ARCHIVE_PDF_PASSWORDS=true` writes supplied PDF passwords **in plaintext** to `report.json`. Keep it disabled unless required. Archives are not exposed via HTTP and have restricted filesystem permissions, but the volume and its backups still require protection. If the archive directory is outside `/app/data`, mount an additional persistent volume.

## Current behavior and limitations

- **“Completed” means the backend has finished submitting the document**, not that it has physically printed. CUPS checks whether the job remains in the local queue for approximately 12 seconds; SumatraPDF reports its own process outcome.
- Print progress represents submission stages, not the number of pages printed.
- Files are stored in `/app/data/uploads/` in Docker (or in the directory set with `WEBPRINTER_DATA_DIR`). The `webprinter_data` volume persists both files and SQLite across container restarts and recreation. Completed and failed print jobs remove their source files.
- Image layout applies only to image files. Images are rendered into temporary A4 PDFs, automatically rotated to match portrait or landscape orientation. Fit leaves a small white margin; Fill crops from the center. Physical edge-to-edge printing still depends on printer margins and driver support. Animated GIFs and WebP files print their first frame; multi-page TIFFs print all frames.
- Completed uploads expire 60 minutes after upload, regardless of browser activity. Incomplete uploads expire 60 minutes after their last chunk. Cleanup runs on startup and every 5 minutes, including crash-orphaned files. Set `WEBPRINTER_UPLOAD_TTL_MINUTES` to customize the TTL.
- An `HttpOnly` cookie identifies the browser session. Refreshing or reopening the page restores unexpired uploads. SQLite persists upload metadata, while job status remains in memory. Run one Uvicorn process, without multiple `--workers`. PDF passwords must be reentered after a refresh.
- API key checks cover only `POST /print`. The web UI and `/jobs` remain accessible without a key. The server accepts at most 5,000 chunks per upload with no explicit total byte limit.
- Use the application only on a trusted network. Before exposing it to untrusted networks, provide access controls, HTTPS, and request limits, for example through a reverse proxy. Docker Compose publishes the HTTP port without restricting it to localhost.

## Troubleshooting

- **HTTP 401**. Check that `X-API-Key` matches `WEBPRINTER_API_KEY` and the proxy forwards the header. Recreate the container after changing `.env`.
- **HTTP 409 with `dry_run`**. The simulation succeeded. Read `detail` or look for `saved=` in the logs to locate the PDF.
- **HTTP 422**. Check the multipart `file` field and use `true` or `false` for `dry_run`.

- **Backend not ready / no printers:** check the requirements and printers configured on the server; for CUPS, check `lpstat -r`, `lpstat -a`, and `lpstat -d`.
- **Toner unavailable:** check `ipptool` and the printer's IPP support. Missing toner levels do not prevent printing.
- **PDF rejected:** make sure it is not corrupted and the password is correct. After a failed submission, you may need to upload the file again.
- **Container issues:** inspect `docker compose logs webprinter` and check the printer name, URI, and reachability from the container.
- **`lpadmin: Success` followed by a warning:** CUPS can report a misleading error when the printer does not support IPP Everywhere or the configured IPP URI is incorrect. The web server starts even if printer setup fails. Inspect `docker compose exec webprinter sh -c 'lpstat -t; tail -n 50 /var/log/cups/error_log'` and check the printer URI and IPP Everywhere compatibility before printing.

## License

Distributed under the MIT license. See [LICENSE](LICENSE).
