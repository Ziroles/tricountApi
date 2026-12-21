"""
Statistics page for the operator, behind SPLITTICKET_STATS_KEY.

Everything here answers 404 while the key is missing or too short: a disabled
feature must not even confirm that it exists.

The page is three static files served by the API itself — no build step, no
extra container, no third-party script. It is only meant to be opened from this
origin: the key header is not in the CORS allow-list, so another site cannot
make a browser send it.
"""

from __future__ import annotations

import hmac
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.responses import FileResponse

from .. import config, db, stats
from .receipts import remove_receipt

logger = logging.getLogger("splitticket.stats")

router = APIRouter(tags=["stats"])

STATIC_DIR = Path(__file__).resolve().parent.parent / "static" / "stats"
FILES = {
    "": ("index.html", "text/html; charset=utf-8"),
    "app.js": ("app.js", "text/javascript; charset=utf-8"),
    "app.css": ("app.css", "text/css; charset=utf-8"),
}

# The page only talks to this origin, and renders data through textContent: a
# label read off a receipt by OCR is untrusted, the CSP is the second lock.
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self';"
        " img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail={"code": "not_found", "reason": "Not found."})


def require_enabled() -> None:
    if not config.STATS_ENABLED:
        raise _not_found()


def require_stats_key(x_stats_key: str | None = Header(default=None)) -> None:
    """Constant-time check of the operator key, sent in the X-Stats-Key header."""
    require_enabled()
    if x_stats_key is None or not hmac.compare_digest(
        x_stats_key.strip().encode(), config.STATS_KEY.encode()
    ):
        raise HTTPException(
            status_code=401,
            detail={"code": "stats_key_invalid", "reason": "Invalid stats key."},
        )


@router.get("/stats", include_in_schema=False, dependencies=[Depends(require_enabled)])
@router.get("/stats/{name:path}", include_in_schema=False, dependencies=[Depends(require_enabled)])
def page(name: str = "") -> FileResponse:
    # A fixed allow-list, never a path built from the URL.
    if name not in FILES:
        raise _not_found()
    filename, media_type = FILES[name]
    return FileResponse(STATIC_DIR / filename, media_type=media_type, headers=SECURITY_HEADERS)


@router.get("/v1/stats", dependencies=[Depends(require_stats_key)])
def instance_stats(response: Response) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    groups = []
    for group in db.query("SELECT id, title, currency, members_json FROM tricount_group"):
        receipts = (
            {
                "id": row["id"],
                "total_cents": row["total_cents"],
                "merchant": row["merchant"],
                "purchase_date": row["purchase_date"],
                "created_at": row["created_at"],
                "document": db.loads(row["document"], {}),
            }
            # A cursor, not fetchall: receipts are read one at a time.
            for row in db.connect().execute(
                "SELECT id, total_cents, merchant, purchase_date, created_at, document"
                " FROM receipt WHERE group_id = ? ORDER BY created_at DESC",
                (group["id"],),
            )
        )
        groups.append(
            stats.group_stats(
                group["title"], group["currency"], db.loads(group["members_json"], []), receipts
            )
        )
    groups.sort(key=lambda group: -group["totalCents"])
    return {"groups": groups}


def backup() -> Path:
    """Consistent copy of the live database (SQLite online backup, safe under WAL)."""
    folder = config.DATA_DIR / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"splitticket-{datetime.now(timezone.utc):%Y%m%d-%H%M%S-%f}.sqlite3"
    destination = sqlite3.connect(target)
    try:
        db.connect().backup(destination)
    finally:
        destination.close()
    return target


@router.delete(
    "/v1/stats/receipts/{receipt_id}", status_code=204, dependencies=[Depends(require_stats_key)]
)
def delete_receipt(receipt_id: str) -> None:
    """
    Delete a receipt from the operator page — a misread 10 000 € that skews every
    figure. The database is copied to $DATA_DIR/backups/ first: this is the only
    way back. The photo is not in the copy, and Tricount is not touched.
    """
    row = db.query_one("SELECT id, group_id FROM receipt WHERE id = ?", (receipt_id,))
    if row is None:
        raise _not_found()
    copy = backup()
    remove_receipt(row)
    logger.warning("receipt %s deleted from the stats page, backup %s", receipt_id, copy.name)
