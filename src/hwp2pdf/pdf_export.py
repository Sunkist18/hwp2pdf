"""Headless Chromium driver for webhwp PDF export.

Hancom Docs has no server-side fileId->PDF endpoint. The editor loads
documents through an OT engine over WebSocket, and /webhwp/handler/convert
only returns a valid revision after that. We let Playwright handle the
editor side and then call convert/download through its session.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, quote, urlparse

from .errors import ConvertError


WEBHWP = "https://webhwp.hancomdocs.com"
CONVERT_OK = 200
REQUIRED_PARAMS = ("userSession", "fileName", "smb", "open")


def export_pdf(
    editor_open_url: str,
    session_id: str,
    access_token: str,
    output_path: Path,
    timeout: float = 180.0,
    on_status: Callable[[str], None] | None = None,
) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise ConvertError("playwright not installed") from e

    def log(msg: str) -> None:
        if on_status:
            on_status(msg)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(accept_downloads=True)
            cookies: list[dict[str, Any]] = [
                {
                    "name": "session_id",
                    "value": session_id,
                    "domain": ".hancomdocs.com",
                    "path": "/",
                },
            ]
            if access_token:
                cookies.append(
                    {
                        "name": "access_token",
                        "value": access_token,
                        "domain": ".hancomdocs.com",
                        "path": "/",
                    }
                )
            ctx.add_cookies(cookies)

            page = ctx.new_page()

            log("navigating to editor")
            page.goto(editor_open_url, wait_until="domcontentloaded", timeout=60_000)
            page.wait_for_url("**webhwp.hancomdocs.com/webhwp/**", timeout=60_000)

            doc_id = _extract_doc_id(page.url)
            if not doc_id:
                raise ConvertError(f"no docId in url: {page.url}")

            params = _read_session_params(page, doc_id)
            missing = [k for k in REQUIRED_PARAMS if not params.get(k)]
            if missing:
                raise ConvertError(f"missing session params: {missing}")

            # networkidle is flaky with the editor's long-poll XHRs.
            try:
                page.wait_for_load_state("networkidle", timeout=30_000)
            except Exception:
                pass

            log(f"waiting for OT sync (docId={doc_id})")
            revision = _poll_convert(
                page,
                doc_id=doc_id,
                file_name=params["fileName"],
                user_session=params["userSession"],
                timeout=timeout,
                on_status=log,
            )

            log(f"downloading pdf (revision={revision})")
            pdf_bytes = _download_pdf(
                page,
                doc_id=doc_id,
                revision=revision,
                file_name=params["fileName"],
                user_session=params["userSession"],
                smb=params["smb"],
                open_param=params["open"],
            )

            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(pdf_bytes)
        finally:
            browser.close()


def _extract_doc_id(url: str) -> str | None:
    qs = parse_qs(urlparse(url).query)
    vals = qs.get("docId")
    return vals[0] if vals else None


def _read_session_params(page: Any, doc_id: str) -> dict[str, str]:
    # The editor bootstraps from sessionStorage[<docId>_session], populated
    # by the bridging /open SPA page. We also look at any require_params
    # divs in case the DOM form is there.
    script = """
    (docId) => {
      const out = {};
      const raw = sessionStorage.getItem(docId + '_session');
      if (raw) Object.assign(out, JSON.parse(raw));
      document.querySelectorAll('.require_params').forEach(el => {
        if (el.id && !(el.id in out)) out[el.id] = el.innerHTML;
      });
      return out;
    }
    """
    return page.evaluate(script, doc_id) or {}


def _poll_convert(
    page: Any,
    *,
    doc_id: str,
    file_name: str,
    user_session: str,
    timeout: float,
    on_status: Callable[[str], None],
) -> int:
    url = f"{WEBHWP}/webhwp/handler/convert/{doc_id}"
    deadline = time.monotonic() + timeout
    delay = 1.0
    last: Any = None

    while time.monotonic() < deadline:
        resp = page.request.get(
            url,
            params={
                "docName": file_name,
                "userSession": user_session,
                "fileExt": "pdf",
            },
            timeout=30_000,
        )
        if resp.status == 200:
            data = resp.json()
            last = data
            rev = data.get("revision", -1)
            if data.get("resultCode") == CONVERT_OK and rev >= 0:
                return int(rev)
            on_status(f"convert wait (code={data.get('resultCode')}, rev={rev})")
        else:
            last = f"HTTP {resp.status}"

        time.sleep(delay)
        delay = min(delay * 1.5, 5.0)

    raise ConvertError(f"convert timeout after {timeout:.0f}s: {last}")


def _download_pdf(
    page: Any,
    *,
    doc_id: str,
    revision: int,
    file_name: str,
    user_session: str,
    smb: str,
    open_param: str,
) -> bytes:
    url = f"{WEBHWP}/webhwp/handler/download/{doc_id}/{quote(file_name, safe='')}"
    resp = page.request.get(
        url,
        params={
            "revision": str(revision),
            "docName": file_name,
            "userSession": user_session,
            "fileExt": "pdf",
            "open": open_param,
            "docId": doc_id,
            "smb": smb,
        },
        timeout=120_000,
    )
    if resp.status != 200:
        raise ConvertError(f"download HTTP {resp.status}: {resp.text()[:200]}")
    body = resp.body()
    if not body.startswith(b"%PDF"):
        raise ConvertError(f"not a pdf: {body[:100]!r}")
    return body
