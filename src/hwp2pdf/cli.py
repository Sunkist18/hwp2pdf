from __future__ import annotations

import time
import uuid
from pathlib import Path

import typer
from rich.console import Console

from .client import HancomDocsClient
from .config import Config
from .errors import Hwp2PdfError
from .pdf_export import export_pdf

app = typer.Typer(
    help="HWP to PDF via Hancom Docs",
    add_completion=False,
    no_args_is_help=True,
)
out = Console()
err = Console(stderr=True)


@app.command()
def convert(
    input_path: Path = typer.Argument(
        ...,
        exists=True,
        dir_okay=False,
        readable=True,
    ),
    output_path: Path = typer.Option(None, "-o", "--output"),
    env_file: Path = typer.Option(None, "--env-file"),
    timeout: float = typer.Option(180.0, "--timeout"),
) -> None:
    """Convert an HWP/HWPX file to PDF via the Hancom Docs web editor."""
    if input_path.suffix.lower() not in (".hwp", ".hwpx"):
        err.print(f"unsupported extension: {input_path.suffix}")
        raise typer.Exit(2)

    if output_path is None:
        output_path = input_path.with_suffix(".pdf")

    try:
        cfg = Config.load(env_file)
    except Hwp2PdfError as e:
        err.print(str(e))
        raise typer.Exit(2)

    try:
        with HancomDocsClient(cfg.session_id, cfg.access_token or None) as client:
            out.print("[1/4] verifying session")
            user = client.verify_session()
            out.print(f"      user={user.get('user_name', '?')}")

            # Unique remote name avoids 03.016 "file is locked" on repeated runs.
            tag = f"{int(time.time())}_{uuid.uuid4().hex[:6]}"
            remote_name = f"{input_path.stem}__hwp2pdf_{tag}{input_path.suffix}"

            out.print(f"[2/4] uploading {input_path.name}")
            upload = client.upload_hwp(input_path, remote_name=remote_name)
            file_id = upload.get("fileId")
            if not file_id:
                err.print(f"no fileId in upload response: {upload}")
                raise typer.Exit(1)

            out.print("[3/4] requesting editor url")
            editor_url = client.get_remote_url(file_id)

            out.print(f"[4/4] converting to pdf -> {output_path}")
            export_pdf(
                editor_open_url=editor_url,
                session_id=cfg.session_id,
                access_token=cfg.access_token,
                output_path=output_path,
                timeout=timeout,
                on_status=lambda msg: out.print(f"      {msg}"),
            )
            out.print(f"done: {output_path}")

    except Hwp2PdfError as e:
        err.print(str(e))
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
