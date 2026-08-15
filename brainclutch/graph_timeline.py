from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .database import BrainclutchDatabase


@dataclass(frozen=True, slots=True)
class GraphRequest:
    center_id: str | None = None
    depth: int = 1
    query: str | None = None
    entity_type: str | None = None
    connector_id: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    min_confidence: float = 0.0
    include_inferred: bool = True
    confirmed_only: bool = False
    owner_scope: str | None = None
    limit: int = 60

    def validated(self) -> "GraphRequest":
        if not 0 <= self.depth <= 2:
            raise ValueError("graph depth must be between 0 and 2")
        if not 0 <= self.min_confidence <= 1:
            raise ValueError("minimum confidence must be between 0 and 1")
        if not 1 <= self.limit <= 100:
            raise ValueError("graph limit must be between 1 and 100")
        if self.query and len(self.query) > 500:
            raise ValueError("graph query is too long")
        if self.owner_scope and self.owner_scope not in {"private", "public", "algorithmic"}:
            raise ValueError("unsupported graph owner scope")
        return self


@dataclass(frozen=True, slots=True)
class GraphResponse:
    center_id: str | None
    nodes: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    edges: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class TimelineRequest:
    granularity: str = "month"
    connector_id: str | None = None
    source_type: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    project: str | None = None
    topic: str | None = None
    entity: str | None = None
    query: str | None = None
    owner_scope: str | None = None
    limit: int = 200
    offset: int = 0

    def validated(self) -> "TimelineRequest":
        if self.granularity not in {"day", "week", "month", "year"}:
            raise ValueError("timeline granularity must be day, week, month, or year")
        if not 1 <= self.limit <= 500:
            raise ValueError("timeline limit must be between 1 and 500")
        if not 0 <= self.offset <= 10_000:
            raise ValueError("timeline offset must be between 0 and 10000")
        if any(value and len(value) > 500 for value in (self.project, self.topic, self.entity, self.query)):
            raise ValueError("timeline filter is too long")
        if self.owner_scope and self.owner_scope not in {"private", "public", "algorithmic"}:
            raise ValueError("unsupported timeline owner scope")
        return self


class GraphTimelineEngine:
    def __init__(self, database: BrainclutchDatabase):
        self.database = database

    @staticmethod
    def _evidence_filter(alias: str, request: GraphRequest, *, edge: bool) -> tuple[list[str], list[Any]]:
        link_table = "edge_evidence" if edge else "entity_evidence"
        link_column = "edge_id" if edge else "entity_id"
        conditions: list[str] = []
        parameters: list[Any] = []
        if request.connector_id or request.date_from or request.date_to or request.owner_scope:
            evidence_conditions = [f"link.{link_column} = {alias}.id"]
            if request.connector_id:
                evidence_conditions.append("sr.connector_id = ?")
                parameters.append(request.connector_id)
            if request.date_from:
                evidence_conditions.append("COALESCE(o.timestamp, o.created_at) >= ?")
                parameters.append(request.date_from)
            if request.date_to:
                evidence_conditions.append("COALESCE(o.timestamp, o.created_at) <= ?")
                parameters.append(request.date_to)
            if request.owner_scope:
                evidence_conditions.append("sr.owner_scope = ?")
                parameters.append(request.owner_scope)
            conditions.append(
                "EXISTS (SELECT 1 FROM " + link_table + " link "
                "JOIN observations o ON o.id = link.observation_id "
                "JOIN source_records sr ON sr.id = o.source_record_id WHERE "
                + " AND ".join(evidence_conditions) + ")"
            )
        return conditions, parameters

    def graph(self, request: GraphRequest) -> GraphResponse:
        request = request.validated()
        node_conditions = ["e.confidence >= ?"]
        node_parameters: list[Any] = [request.min_confidence]
        if request.query:
            node_conditions.append("instr(lower(e.canonical_name || ' ' || e.aliases), lower(?)) > 0")
            node_parameters.append(request.query)
        if request.entity_type:
            node_conditions.append("e.type = ?")
            node_parameters.append(request.entity_type)
        evidence_conditions, evidence_parameters = self._evidence_filter("e", request, edge=False)
        node_conditions.extend(evidence_conditions)
        node_parameters.extend(evidence_parameters)

        with self.database.connect(readonly=True) as connection:
            if request.center_id:
                neighborhood = connection.execute(
                    """
                    WITH RECURSIVE neighborhood(id, depth) AS (
                        SELECT ?, 0
                        UNION
                        SELECT CASE WHEN edge.from_entity_id = neighborhood.id
                                   THEN edge.to_entity_id ELSE edge.from_entity_id END,
                               neighborhood.depth + 1
                        FROM edges edge JOIN neighborhood
                          ON edge.from_entity_id = neighborhood.id OR edge.to_entity_id = neighborhood.id
                        WHERE neighborhood.depth < ?
                    )
                    SELECT DISTINCT id FROM neighborhood LIMIT ?
                    """,
                    (request.center_id, request.depth, request.limit + 1),
                ).fetchall()
                candidate_ids = [row[0] for row in neighborhood]
                truncated = len(candidate_ids) > request.limit
                candidate_ids = candidate_ids[: request.limit]
                if not candidate_ids:
                    return GraphResponse(center_id=request.center_id)
                placeholders = ",".join("?" for _ in candidate_ids)
                node_conditions.insert(0, f"e.id IN ({placeholders})")
                node_parameters = [*candidate_ids, *node_parameters]
            else:
                truncated = connection.execute("SELECT COUNT(*) FROM entities").fetchone()[0] > request.limit

            node_sql = f"""
                SELECT e.id, e.type, e.canonical_name, e.aliases, e.properties,
                       e.confidence, e.claim_status, e.created_at, e.updated_at,
                       (SELECT COUNT(*) FROM edges all_edges
                        WHERE all_edges.from_entity_id = e.id OR all_edges.to_entity_id = e.id) AS degree,
                       (SELECT group_concat(DISTINCT sr.connector_id)
                        FROM entity_evidence ee
                        JOIN observations o ON o.id = ee.observation_id
                        JOIN source_records sr ON sr.id = o.source_record_id
                        WHERE ee.entity_id = e.id) AS connectors
                FROM entities e
                WHERE {' AND '.join(node_conditions)}
                ORDER BY degree DESC, e.confidence DESC, e.canonical_name
                LIMIT ?
            """
            node_rows = connection.execute(node_sql, [*node_parameters, request.limit]).fetchall()
            node_ids = [row["id"] for row in node_rows]
            if not node_ids:
                return GraphResponse(center_id=request.center_id, truncated=truncated)

            edge_conditions = [
                f"edge.from_entity_id IN ({','.join('?' for _ in node_ids)})",
                f"edge.to_entity_id IN ({','.join('?' for _ in node_ids)})",
                "edge.confidence >= ?",
            ]
            edge_parameters: list[Any] = [*node_ids, *node_ids, request.min_confidence]
            if request.confirmed_only:
                edge_conditions.append("edge.claim_status = 'user_confirmed'")
            elif not request.include_inferred:
                edge_conditions.append("edge.claim_status <> 'inferred'")
            edge_evidence_conditions, edge_evidence_parameters = self._evidence_filter("edge", request, edge=True)
            edge_conditions.extend(edge_evidence_conditions)
            edge_parameters.extend(edge_evidence_parameters)
            edge_rows = connection.execute(
                f"""
                SELECT edge.id, edge.from_entity_id, edge.relationship, edge.to_entity_id,
                       edge.confidence, edge.claim_status, edge.properties, edge.created_at,
                       COUNT(ee.observation_id) AS evidence_count
                FROM edges edge LEFT JOIN edge_evidence ee ON ee.edge_id = edge.id
                WHERE {' AND '.join(edge_conditions)}
                GROUP BY edge.id ORDER BY edge.confidence DESC, edge.created_at DESC
                """,
                edge_parameters,
            ).fetchall()

        rendered_degree: dict[str, int] = {node_id: 0 for node_id in node_ids}
        edges: list[dict[str, Any]] = []
        for row in edge_rows:
            edge = dict(row)
            edge["properties"] = json.loads(edge["properties"])
            edges.append(edge)
            rendered_degree[edge["from_entity_id"]] += 1
            rendered_degree[edge["to_entity_id"]] += 1
        nodes: list[dict[str, Any]] = []
        for row in node_rows:
            node = dict(row)
            node["aliases"] = json.loads(node["aliases"])
            node["properties"] = json.loads(node["properties"])
            node["connectors"] = node["connectors"].split(",") if node["connectors"] else []
            node["has_more_neighbors"] = node["degree"] > rendered_degree[node["id"]]
            nodes.append(node)
        return GraphResponse(
            center_id=request.center_id,
            nodes=tuple(nodes),
            edges=tuple(edges),
            truncated=truncated,
        )

    def edge_evidence(self, edge_id: str) -> dict[str, Any] | None:
        with self.database.connect(readonly=True) as connection:
            edge = connection.execute(
                """
                SELECT edge.id, edge.relationship, edge.confidence, edge.claim_status,
                       edge.properties, edge.created_at,
                       source.canonical_name AS source_name, target.canonical_name AS target_name,
                       source.id AS source_entity_id, target.id AS target_entity_id
                FROM edges edge
                JOIN entities source ON source.id = edge.from_entity_id
                JOIN entities target ON target.id = edge.to_entity_id
                WHERE edge.id = ?
                """,
                (edge_id,),
            ).fetchone()
            if not edge:
                return None
            evidence = connection.execute(
                """
                SELECT o.id AS observation_id, o.timestamp, o.text, o.claim_status,
                       sr.id AS source_record_id, sr.connector_id, sr.source_type,
                       sr.source_uri, sr.content_hash, sr.owner_scope
                FROM edge_evidence ee
                JOIN observations o ON o.id = ee.observation_id
                JOIN source_records sr ON sr.id = o.source_record_id
                WHERE ee.edge_id = ?
                ORDER BY COALESCE(o.timestamp, o.created_at) DESC LIMIT 100
                """,
                (edge_id,),
            ).fetchall()
        result = dict(edge)
        result["properties"] = json.loads(result["properties"])
        result["evidence"] = [dict(row) for row in evidence]
        return result

    def graph_options(self) -> dict[str, Any]:
        with self.database.connect(readonly=True) as connection:
            entity_types = [dict(row) for row in connection.execute(
                "SELECT type AS id, COUNT(*) AS count FROM entities GROUP BY type ORDER BY type"
            )]
            relationships = [dict(row) for row in connection.execute(
                "SELECT relationship AS id, COUNT(*) AS count FROM edges GROUP BY relationship ORDER BY relationship"
            )]
            connectors = [dict(row) for row in connection.execute(
                "SELECT sr.connector_id AS id, COUNT(DISTINCT ee.entity_id) AS count "
                "FROM entity_evidence ee JOIN observations o ON o.id = ee.observation_id "
                "JOIN source_records sr ON sr.id = o.source_record_id GROUP BY sr.connector_id ORDER BY sr.connector_id"
            )]
        return {"entity_types": entity_types, "relationships": relationships, "connectors": connectors}

    @staticmethod
    def _bucket(value: str, granularity: str) -> tuple[str, str]:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if granularity == "day":
                return parsed.strftime("%Y-%m-%d"), parsed.strftime("%A, %d %B %Y")
            if granularity == "week":
                year, week, _ = parsed.isocalendar()
                return f"{year}-W{week:02d}", f"Week {week}, {year}"
            if granularity == "year":
                return parsed.strftime("%Y"), parsed.strftime("%Y")
            return parsed.strftime("%Y-%m"), parsed.strftime("%B %Y")
        except ValueError:
            key = value[:10] if granularity == "day" else value[:7] if granularity == "month" else value[:4]
            return key, key

    def timeline(self, request: TimelineRequest) -> dict[str, Any]:
        request = request.validated()
        conditions: list[str] = []
        parameters: list[Any] = []
        for column, value in (("sr.connector_id", request.connector_id), ("sr.source_type", request.source_type)):
            if value:
                conditions.append(f"{column} = ?")
                parameters.append(value)
        if request.owner_scope:
            conditions.append("sr.owner_scope = ?")
            parameters.append(request.owner_scope)
        if request.date_from:
            conditions.append("COALESCE(ep.timestamp, ep.created_at) >= ?")
            parameters.append(request.date_from)
        if request.date_to:
            conditions.append("COALESCE(ep.timestamp, ep.created_at) <= ?")
            parameters.append(request.date_to)
        if request.query:
            conditions.append("instr(lower(ep.title || ' ' || ep.summary), lower(?)) > 0")
            parameters.append(request.query)
        for value, expression in (
            (request.entity, "o.entity_mentions"),
            (request.topic, "o.entity_mentions || ' ' || o.text"),
            (request.project, "COALESCE(json_extract(o.structured_metadata, '$.project'), '') || ' ' || o.entity_mentions"),
        ):
            if value:
                conditions.append(
                    "EXISTS (SELECT 1 FROM observations o WHERE o.source_record_id = ep.source_record_id "
                    "AND (ep.session_id IS NULL OR o.session_id = ep.session_id) "
                    f"AND instr(lower({expression}), lower(?)) > 0)"
                )
                parameters.append(value)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        with self.database.connect(readonly=True) as connection:
            total = connection.execute(
                f"SELECT COUNT(*) FROM episodes ep JOIN source_records sr ON sr.id = ep.source_record_id {where}",
                parameters,
            ).fetchone()[0]
            rows = connection.execute(
                f"""
                SELECT ep.id, ep.title, ep.summary, ep.timestamp, ep.created_at, ep.session_id,
                       ep.confidence, ep.claim_status, ep.source_record_id,
                       sr.connector_id, sr.source_type, sr.source_uri, sr.owner_scope
                FROM episodes ep JOIN source_records sr ON sr.id = ep.source_record_id
                {where}
                ORDER BY COALESCE(ep.timestamp, ep.created_at) DESC, ep.id
                LIMIT ? OFFSET ?
                """,
                [*parameters, request.limit, request.offset],
            ).fetchall()
        groups: list[dict[str, Any]] = []
        group_by_key: dict[str, dict[str, Any]] = {}
        for row in rows:
            item = dict(row)
            item["occurred_at"] = item["timestamp"] or item["created_at"]
            key, label = self._bucket(item["occurred_at"], request.granularity)
            if key not in group_by_key:
                group = {"key": key, "label": label, "episodes": []}
                group_by_key[key] = group
                groups.append(group)
            group_by_key[key]["episodes"].append(item)
        return {
            "granularity": request.granularity,
            "total": total,
            "limit": request.limit,
            "offset": request.offset,
            "groups": groups,
        }

    def timeline_options(self) -> dict[str, Any]:
        with self.database.connect(readonly=True) as connection:
            connectors = [dict(row) for row in connection.execute(
                "SELECT sr.connector_id AS id, COUNT(*) AS count FROM episodes ep "
                "JOIN source_records sr ON sr.id = ep.source_record_id GROUP BY sr.connector_id ORDER BY sr.connector_id"
            )]
            source_types = [dict(row) for row in connection.execute(
                "SELECT sr.source_type AS id, COUNT(*) AS count FROM episodes ep "
                "JOIN source_records sr ON sr.id = ep.source_record_id GROUP BY sr.source_type ORDER BY sr.source_type"
            )]
            dates = connection.execute(
                "SELECT MIN(COALESCE(timestamp, created_at)) AS earliest, "
                "MAX(COALESCE(timestamp, created_at)) AS latest FROM episodes"
            ).fetchone()
        return {"connectors": connectors, "source_types": source_types, "date_range": dict(dates)}
