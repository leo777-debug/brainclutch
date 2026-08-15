from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from ..connectors import BrainclutchConnector, ConnectorManifest
from ..models import ImportedObservation, ImportedRecord
from .common import canonical_json_bytes, content_hash, read_source_bytes

MAX_BROWSER_VISITS = 10_000
KNOWN_HISTORY_NAMES = frozenset({"history", "places.sqlite"})


def _bounded(value: object, limit: int) -> str:
    return str(value or "").replace("\x00", "").strip()[:limit]


def _safe_web_url(value: object) -> str | None:
    text = _bounded(value, 4096)
    try:
        parsed = urlsplit(text)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return None
        host = parsed.hostname.encode("idna").decode("ascii").lower()
        if parsed.port is not None:
            host = f"{host}:{parsed.port}"
        return urlunsplit((parsed.scheme.lower(), host, parsed.path[:2048], parsed.query[:2048], ""))
    except (UnicodeError, ValueError):
        return None


def _chrome_timestamp(value: object) -> str | None:
    try:
        parsed = datetime(1601, 1, 1, tzinfo=UTC) + timedelta(microseconds=int(value))
        if parsed.year < 1970 or parsed > datetime.now(UTC) + timedelta(days=2):
            return None
        return parsed.isoformat()
    except (OverflowError, TypeError, ValueError):
        return None


def _firefox_timestamp(value: object) -> str | None:
    try:
        parsed = datetime.fromtimestamp(int(value) / 1_000_000, UTC)
        if parsed.year < 1970 or parsed > datetime.now(UTC) + timedelta(days=2):
            return None
        return parsed.isoformat()
    except (OSError, OverflowError, TypeError, ValueError):
        return None


def _history_files(source: Path):
    resolved = source.resolve(strict=True)
    candidates = [resolved] if resolved.is_file() else resolved.rglob("*")
    for candidate in sorted(candidates, key=lambda item: str(item).lower()):
        if candidate.is_symlink() or not candidate.is_file():
            continue
        if candidate.name.lower() in KNOWN_HISTORY_NAMES:
            yield candidate


def _read_visits(raw: bytes) -> tuple[str, list[dict[str, object]]]:
    if not raw.startswith(b"SQLite format 3\x00"):
        raise ValueError("browser history source is not a SQLite database")
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        connection.deserialize(raw)
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        visits: list[dict[str, object]] = []
        if {"urls", "visits"} <= tables:
            rows = connection.execute(
                "SELECT u.url, u.title, v.visit_time, v.transition "
                "FROM visits v JOIN urls u ON u.id=v.url "
                "ORDER BY v.visit_time DESC LIMIT ?",
                (MAX_BROWSER_VISITS,),
            ).fetchall()
            for row in reversed(rows):
                url = _safe_web_url(row["url"])
                if url:
                    visits.append({
                        "url": url,
                        "title": _bounded(row["title"], 1000),
                        "timestamp": _chrome_timestamp(row["visit_time"]),
                        "transition": int(row["transition"] or 0),
                    })
            family = "chromium"
        elif {"moz_places", "moz_historyvisits"} <= tables:
            rows = connection.execute(
                "SELECT p.url, p.title, v.visit_date, v.visit_type "
                "FROM moz_historyvisits v JOIN moz_places p ON p.id=v.place_id "
                "ORDER BY v.visit_date DESC LIMIT ?",
                (MAX_BROWSER_VISITS,),
            ).fetchall()
            for row in reversed(rows):
                url = _safe_web_url(row["url"])
                if url:
                    visits.append({
                        "url": url,
                        "title": _bounded(row["title"], 1000),
                        "timestamp": _firefox_timestamp(row["visit_date"]),
                        "transition": int(row["visit_type"] or 0),
                    })
            family = "firefox"
        else:
            raise ValueError("SQLite source does not have a supported Chromium or Firefox history schema")
    except sqlite3.DatabaseError as error:
        raise ValueError("browser history database is invalid or not a consistent copied snapshot") from error
    finally:
        connection.close()
    if not visits:
        raise ValueError("browser history contains no supported HTTP or HTTPS visits")
    return family, visits


class BrowserHistoryConnector(BrainclutchConnector):
    manifest = ConnectorManifest(
        id="browser-history",
        name="Browser History Snapshot",
        version="1.0.0",
        network_required=False,
        filesystem_read=True,
    )

    def __init__(self, source: Path):
        self.source = Path(source)

    async def validate(self) -> None:
        if self.source.is_symlink():
            raise ValueError("symlink sources are not supported")
        resolved = self.source.resolve(strict=True)
        if not (resolved.is_file() or resolved.is_dir()):
            raise ValueError("browser history source must be a copied database or profile directory")
        if not any(_history_files(resolved)):
            raise ValueError("no Chromium History or Firefox places.sqlite snapshot was found")

    async def enumerate(self):
        for path in _history_files(self.source):
            yield path

    async def read(self, source: Path) -> tuple[ImportedRecord, ...]:
        raw = read_source_bytes(source)
        family, visits = _read_visits(raw)
        groups: dict[str, list[dict[str, object]]] = defaultdict(list)
        for visit in visits:
            timestamp = visit.get("timestamp")
            groups[str(timestamp)[:10] if timestamp else "unknown-date"].append(visit)

        source_digest = content_hash(raw)
        records: list[ImportedRecord] = []
        for day, items in sorted(groups.items()):
            evidence = canonical_json_bytes({"browser_family": family, "day": day, "visits": items})
            observations = tuple(
                ImportedObservation(
                    text=f"Visited {item['title'] or item['url']}\n{item['url']}",
                    timestamp=item.get("timestamp") if isinstance(item.get("timestamp"), str) else None,
                    structured_metadata={
                        "browser_family": family,
                        "url": item["url"],
                        "host": urlsplit(str(item["url"])).hostname,
                        "transition": item["transition"],
                    },
                    entity_mentions=[urlsplit(str(item["url"])).hostname or ""],
                    importance=0.35,
                )
                for item in items
            )
            digest = content_hash(evidence)
            records.append(ImportedRecord(
                connector_id=self.manifest.id,
                source_type="browser_history",
                source_uri=f"{source.resolve().as_uri()}#history-day={day}",
                title=f"{family.title()} browsing · {day}",
                summary=f"Read-only {family} history snapshot with {len(items)} web visits",
                content_hash=digest,
                evidence_bytes=evidence,
                evidence_extension=".json",
                observations=observations,
                external_id=f"{source.name}:{day}:{digest[:12]}",
                original_timestamp=observations[0].timestamp,
                session_id=f"browser:{family}:{day}",
                raw_metadata={
                    "browser_family": family,
                    "source_file": source.name,
                    "source_snapshot_sha256": source_digest,
                    "visit_count": len(items),
                },
            ))
        return tuple(records)

    async def health_check(self) -> dict[str, object]:
        try:
            await self.validate()
            return {"status": "ok", "network": "offline", "source": str(self.source.resolve())}
        except (OSError, ValueError) as error:
            return {"status": "error", "network": "offline", "error": str(error)}
