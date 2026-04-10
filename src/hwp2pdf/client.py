from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from .errors import AuthError, Hwp2PdfError, UploadError

SUCCESS = "01.000"


class HancomDocsClient:
    """Minimal Hancom Docs REST client. Reverse-engineered from the
    official Chrome extension (hghicfdlhiabmmmcmdbbcgiodijhnihl)."""

    BASE_URL = "https://api.hancomdocs.com/mydrive"
    ROOT_FID = "m:0"

    def __init__(
        self,
        session_id: str,
        access_token: str | None = None,
        timeout: float = 120.0,
    ):
        cookies = {"session_id": session_id}
        if access_token:
            cookies["access_token"] = access_token
        self._http = httpx.Client(
            base_url=self.BASE_URL,
            headers={"x-zeropc-mapi-sid": session_id},
            cookies=cookies,
            timeout=httpx.Timeout(timeout, connect=10.0),
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "HancomDocsClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def verify_session(self) -> dict:
        r = self._http.get("/mobile/getUserInfo")
        r.raise_for_status()
        payload = r.json()
        if payload.get("code") != SUCCESS:
            raise AuthError(f"session invalid (code={payload.get('code')})")
        return payload.get("data") or {}

    def upload_hwp(self, path: Path, remote_name: str | None = None) -> dict:
        if not path.is_file():
            raise UploadError(f"file not found: {path}")

        file_name = remote_name or path.name
        with path.open("rb") as f:
            files = {"file": (file_name, f, "application/octet-stream")}
            r = self._http.post(
                "/mobile/uploadFid",
                params={"fid": self.ROOT_FID, "name": file_name},
                files=files,
            )
        r.raise_for_status()

        payload = r.json()
        if payload.get("code") != SUCCESS:
            raise UploadError(
                f"upload failed (code={payload.get('code')}): "
                f"{payload.get('reason', '')}"
            )
        result = payload.get("result") or {}
        if not result:
            raise UploadError(f"empty upload response: {payload}")
        return result

    def get_remote_url(self, file_id: str, open_type: str = "WebOffice") -> str:
        r = self._http.get(
            "/mobile/v2/remoteUrl",
            params={"fileId": file_id, "openType": open_type},
        )
        r.raise_for_status()

        payload = r.json()
        if payload.get("code") != SUCCESS:
            raise Hwp2PdfError(
                f"remoteUrl failed (code={payload.get('code')}): "
                f"{payload.get('reason', '')}"
            )

        # /mobile/v2/remoteUrl puts fields at the top level, not under `result`.
        url = payload.get("url")
        if not url:
            raise Hwp2PdfError(f"no url in response: {payload}")
        return url
