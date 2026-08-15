from __future__ import annotations

import hashlib
import re
from datetime import UTC
from email import policy
from email.message import EmailMessage, Message
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser
from itertools import islice
from pathlib import Path

from ..connectors import BrainclutchConnector, ConnectorManifest
from ..models import ImportedObservation, ImportedRecord
from .common import content_hash, iter_regular_files, read_source_bytes

MAX_EMAIL_MESSAGES = 10_000
MAX_EMAIL_BODY_CHARS = 100_000
MBOX_SEPARATOR = re.compile(br"(?m)^From [^\r\n]*\r?\n")


class _HTMLText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.ignored = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() in {"script", "style"}:
            self.ignored += 1
        elif tag.lower() in {"p", "div", "br", "li", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style"} and self.ignored:
            self.ignored -= 1

    def handle_data(self, data: str) -> None:
        if not self.ignored:
            self.parts.append(data)


def _clean(value: object, limit: int) -> str:
    return str(value or "").replace("\x00", "").strip()[:limit]


def _message_timestamp(value: object) -> str | None:
    try:
        parsed = parsedate_to_datetime(str(value))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def _part_text(part: Message) -> str:
    try:
        value = part.get_content()
    except (LookupError, TypeError, UnicodeError):
        payload = part.get_payload(decode=True) or b""
        value = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    return _clean(value, MAX_EMAIL_BODY_CHARS)


def _body_text(message: Message) -> str:
    plain: list[str] = []
    html: list[str] = []
    parts = list(islice(message.walk(), 200)) if message.is_multipart() else [message]
    for part in parts:
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        content_type = part.get_content_type().lower()
        if content_type == "text/plain":
            plain.append(_part_text(part))
        elif content_type == "text/html":
            html.append(_part_text(part))
    if plain:
        return "\n\n".join(item for item in plain if item)[:MAX_EMAIL_BODY_CHARS]
    if html:
        parser = _HTMLText()
        parser.feed("\n".join(html)[:MAX_EMAIL_BODY_CHARS * 2])
        return re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)).strip()[:MAX_EMAIL_BODY_CHARS]
    return ""


def _mbox_messages(raw: bytes):
    separators = list(MBOX_SEPARATOR.finditer(raw))
    if not separators:
        yield raw
        return
    for index, separator in enumerate(separators[:MAX_EMAIL_MESSAGES]):
        start = separator.end()
        end = separators[index + 1].start() if index + 1 < len(separators) else len(raw)
        message = raw[start:end].rstrip(b"\r\n")
        if message:
            yield message


def _email_record(raw_message: bytes, source: Path, index: int) -> ImportedRecord | None:
    try:
        message: EmailMessage = BytesParser(policy=policy.default).parsebytes(raw_message)
    except (TypeError, ValueError) as error:
        raise ValueError(f"email message {index} could not be parsed") from error
    subject = _clean(message.get("subject"), 1000) or "No subject"
    sender = _clean(message.get("from"), 2000)
    recipients = _clean(message.get("to"), 4000)
    cc = _clean(message.get("cc"), 4000)
    body = _body_text(message)
    if not any((subject != "No subject", sender, recipients, body)):
        return None
    timestamp = _message_timestamp(message.get("date"))
    digest = content_hash(raw_message)
    message_id = _clean(message.get("message-id"), 1000) or digest[:24]
    thread_seed = _clean(message.get("references") or message.get("in-reply-to") or subject.lower(), 4000)
    thread_id = hashlib.sha256(thread_seed.encode("utf-8", errors="replace")).hexdigest()[:20]
    addresses = sorted({
        address.lower()
        for _, address in getaddresses([sender, recipients, cc])
        if address and len(address) <= 320
    })[:100]
    text = "\n".join(
        value for value in (
            f"Subject: {subject}",
            f"From: {sender}" if sender else "",
            f"To: {recipients}" if recipients else "",
            f"Cc: {cc}" if cc else "",
            "",
            body,
        ) if value
    )[:MAX_EMAIL_BODY_CHARS + 10_000]
    return ImportedRecord(
        connector_id="email-archive",
        source_type="email_message",
        source_uri=f"{source.resolve().as_uri()}#message={digest[:24]}",
        title=subject,
        summary="Read-only email archive message",
        content_hash=digest,
        evidence_bytes=raw_message,
        evidence_extension=".eml",
        observations=(ImportedObservation(
            text=text,
            timestamp=timestamp,
            structured_metadata={
                "from": sender,
                "to": recipients,
                "cc": cc,
                "message_id": message_id,
                "has_attachments": any(
                    part.get_content_disposition() == "attachment"
                    for part in islice(message.walk(), 200)
                ),
            },
            entity_mentions=addresses,
            importance=0.55,
        ),),
        external_id=message_id,
        original_timestamp=timestamp,
        session_id=f"email-thread:{thread_id}",
        raw_metadata={"archive_file": source.name, "message_index": index, "attachment_content_imported": False},
    )


class EmailArchiveConnector(BrainclutchConnector):
    manifest = ConnectorManifest(
        id="email-archive",
        name="Email Archive",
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
            raise ValueError("email source must be an EML file, MBOX file, or directory")
        if not any(iter_regular_files(resolved, {".eml", ".mbox"})):
            raise ValueError("email source contains no .eml or .mbox files")

    async def enumerate(self):
        for path in iter_regular_files(self.source, {".eml", ".mbox"}):
            yield path

    async def read(self, source: Path) -> tuple[ImportedRecord, ...]:
        raw = read_source_bytes(source)
        messages = [raw] if source.suffix.lower() == ".eml" else list(_mbox_messages(raw))
        records = [
            record
            for index, raw_message in enumerate(messages[:MAX_EMAIL_MESSAGES])
            if (record := _email_record(raw_message, source, index)) is not None
        ]
        if not records:
            raise ValueError("email archive contains no recognizable messages")
        return tuple(records)

    async def health_check(self) -> dict[str, object]:
        try:
            await self.validate()
            return {"status": "ok", "network": "offline", "source": str(self.source.resolve())}
        except (OSError, ValueError) as error:
            return {"status": "error", "network": "offline", "error": str(error)}
