from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from .database import BrainclutchDatabase

SEARCH_MEMORY_TYPES = frozenset({"observation", "episode", "entity", "signal", "note"})
SEARCH_SCOPES = frozenset({"private", "public", "algorithmic"})
SEARCH_STATUSES = frozenset({"observed", "inferred", "user_confirmed", "contradicted", "unknown"})
TOKEN = re.compile(r"[^\W_]+(?:[-_.@+][^\W_]+)*", re.UNICODE)


@dataclass(frozen=True, slots=True)
class SearchRequest:
    query: str = ""
    mode: Literal["full_text", "exact"] = "full_text"
    memory_types: tuple[str, ...] = ()
    connector_id: str | None = None
    source_type: str | None = None
    source: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    owner_scope: str | None = None
    claim_status: str | None = None
    entity: str | None = None
    project: str | None = None
    min_confidence: float | None = None
    limit: int = 25
    offset: int = 0

    def validated(self) -> "SearchRequest":
        if self.mode not in {"full_text", "exact"}:
            raise ValueError("mode must be full_text or exact")
        if any(value not in SEARCH_MEMORY_TYPES for value in self.memory_types):
            raise ValueError("unsupported memory type")
        if self.owner_scope and self.owner_scope not in SEARCH_SCOPES:
            raise ValueError("unsupported owner scope")
        if self.claim_status and self.claim_status not in SEARCH_STATUSES:
            raise ValueError("unsupported claim status")
        if self.min_confidence is not None and not 0 <= self.min_confidence <= 1:
            raise ValueError("min_confidence must be between 0 and 1")
        if not 1 <= self.limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        if not 0 <= self.offset <= 10_000:
            raise ValueError("offset must be between 0 and 10000")
        if len(self.query) > 500:
            raise ValueError("query is too long")
        return self


@dataclass(frozen=True, slots=True)
class SearchResponse:
    query: str
    mode: str
    total: int
    limit: int
    offset: int
    results: tuple[dict[str, Any], ...] = field(default_factory=tuple)


def _fts_query(value: str) -> str:
    terms = TOKEN.findall(value)
    if not terms:
        raise ValueError("query does not contain searchable text")
    return " AND ".join(f'"{term.replace(chr(34), chr(34) * 2)}"' for term in terms[:32])


class LocalSearchEngine:
    def __init__(self, database: BrainclutchDatabase):
        self.database = database

    @staticmethod
    def _filters(request: SearchRequest, *, alias: str = "d") -> tuple[list[str], list[Any]]:
        conditions: list[str] = []
        parameters: list[Any] = []
        if request.memory_types:
            placeholders = ",".join("?" for _ in request.memory_types)
            conditions.append(f"{alias}.memory_type IN ({placeholders})")
            parameters.extend(request.memory_types)
        for column, value in (
            ("connector_id", request.connector_id),
            ("source_type", request.source_type),
            ("owner_scope", request.owner_scope),
            ("claim_status", request.claim_status),
        ):
            if value:
                conditions.append(f"{alias}.{column} = ?")
                parameters.append(value)
        if request.source:
            conditions.append(f"lower(COALESCE({alias}.source_uri, '')) LIKE ? ESCAPE '\\'")
            escaped = request.source.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            parameters.append(f"%{escaped}%")
        if request.date_from:
            conditions.append(f"{alias}.occurred_at >= ?")
            parameters.append(request.date_from)
        if request.date_to:
            conditions.append(f"{alias}.occurred_at <= ?")
            parameters.append(request.date_to)
        if request.entity:
            conditions.append(f"instr(lower({alias}.entity_terms), lower(?)) > 0")
            parameters.append(request.entity)
        if request.project:
            conditions.append(f"instr(lower({alias}.project_terms), lower(?)) > 0")
            parameters.append(request.project)
        if request.min_confidence is not None:
            conditions.append(f"{alias}.confidence >= ?")
            parameters.append(request.min_confidence)
        return conditions, parameters

    def search(self, request: SearchRequest) -> SearchResponse:
        request = request.validated()
        filters, filter_parameters = self._filters(request)
        query = request.query.strip()
        use_fts = bool(query) and request.mode == "full_text"
        exact = bool(query) and request.mode == "exact"
        if use_fts:
            filters.insert(0, "search_documents_fts MATCH ?")
            filter_parameters.insert(0, _fts_query(query))
        elif exact:
            filters.insert(
                0,
                "instr(lower(d.title || char(10) || d.body || char(10) || d.entity_terms || char(10) || d.project_terms), lower(?)) > 0",
            )
            filter_parameters.insert(0, query)

        where = f"WHERE {' AND '.join(filters)}" if filters else ""
        join = "JOIN search_documents_fts ON search_documents_fts.rowid = d.rowid" if use_fts else ""
        score = "bm25(search_documents_fts, 5.0, 1.0, 2.0, 2.0)" if use_fts else "0.0"
        snippet = (
            "snippet(search_documents_fts, 1, '', '', ' … ', 28)"
            if use_fts
            else "substr(d.body, 1, 320)"
        )
        order = "score ASC, d.occurred_at DESC" if use_fts else "d.occurred_at DESC"
        select_sql = f"""
            SELECT d.memory_type, d.memory_id, d.source_record_id, d.connector_id,
                   d.source_type, d.source_uri, d.owner_scope, d.occurred_at,
                   d.title, {snippet} AS snippet, d.metadata, d.entity_terms,
                   d.project_terms, d.claim_status, d.confidence, {score} AS score
            FROM search_documents d {join}
            {where}
            ORDER BY {order}
            LIMIT ? OFFSET ?
        """
        count_sql = f"SELECT COUNT(*) FROM search_documents d {join} {where}"
        with self.database.connect(readonly=True) as connection:
            total = connection.execute(count_sql, filter_parameters).fetchone()[0]
            rows = connection.execute(
                select_sql,
                [*filter_parameters, request.limit, request.offset],
            ).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            result = dict(row)
            result["metadata"] = json.loads(result["metadata"])
            result["evidence"] = {
                "source_record_id": result["source_record_id"],
                "source_uri": result["source_uri"],
                "connector_id": result["connector_id"],
            }
            results.append(result)
        return SearchResponse(
            query=query,
            mode=request.mode,
            total=total,
            limit=request.limit,
            offset=request.offset,
            results=tuple(results),
        )

    def options(self) -> dict[str, Any]:
        with self.database.connect(readonly=True) as connection:
            connectors = [
                dict(row)
                for row in connection.execute(
                    "SELECT connector_id AS id, COUNT(*) AS count FROM search_documents "
                    "WHERE connector_id IS NOT NULL GROUP BY connector_id ORDER BY connector_id"
                )
            ]
            sources = [
                dict(row)
                for row in connection.execute(
                    "SELECT source_type AS id, COUNT(*) AS count FROM search_documents "
                    "WHERE source_type IS NOT NULL GROUP BY source_type ORDER BY source_type"
                )
            ]
            memory_types = [
                dict(row)
                for row in connection.execute(
                    "SELECT memory_type AS id, COUNT(*) AS count FROM search_documents GROUP BY memory_type ORDER BY memory_type"
                )
            ]
            dates = connection.execute(
                "SELECT MIN(occurred_at) AS earliest, MAX(occurred_at) AS latest FROM search_documents"
            ).fetchone()
        return {
            "connectors": connectors,
            "source_types": sources,
            "memory_types": memory_types,
            "date_range": dict(dates),
            "owner_scopes": sorted(SEARCH_SCOPES),
            "claim_statuses": sorted(SEARCH_STATUSES),
        }

    def evidence(self, source_record_id: str) -> dict[str, Any] | None:
        with self.database.connect(readonly=True) as connection:
            source = connection.execute(
                "SELECT id, connector_id, source_type, source_uri, external_id, original_timestamp, "
                "collected_at, content_hash, raw_metadata, local_evidence_path, owner_scope, network_origin "
                "FROM source_records WHERE id = ?",
                (source_record_id,),
            ).fetchone()
            if not source:
                return None
            observations = connection.execute(
                "SELECT id, timestamp, substr(text, 1, 500) AS text, claim_status, session_id "
                "FROM observations WHERE source_record_id = ? ORDER BY COALESCE(timestamp, created_at) LIMIT 100",
                (source_record_id,),
            ).fetchall()
        result = dict(source)
        result["raw_metadata"] = json.loads(result["raw_metadata"])
        result["observations"] = [dict(row) for row in observations]
        return result
