from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from .errors import Hwp2PdfError


@dataclass
class Config:
    session_id: str
    access_token: str

    @classmethod
    def load(cls, env_file: Path | None = None) -> "Config":
        if env_file is not None:
            if not env_file.exists():
                raise Hwp2PdfError(f".env not found: {env_file}")
            load_dotenv(env_file, override=True)
        else:
            load_dotenv(override=False)

        sid = os.environ.get("HANCOMDOCS_SESSION_ID", "").strip()
        if not sid:
            raise Hwp2PdfError("HANCOMDOCS_SESSION_ID not set")

        token = os.environ.get("HANCOMDOCS_ACCESS_TOKEN", "").strip()
        return cls(session_id=sid, access_token=token)
