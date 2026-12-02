"""Qdrant vector database adapter (optional dependency)."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any

try:  # Optional dependency
    from qdrant_client import QdrantClient as _QdrantClient
    from qdrant_client.http import models as qmodels
except Exception:  # pragma: no cover - import-time optional dependency handling
    _QdrantClient = None  # type: ignore[assignment]
    qmodels = None  # type: ignore[assignment]


_logger = logging.getLogger(__name__)

_DISTANCE_MAP: dict[str, str] = {
    "Cosine": "Cosine",
    "Dot": "Dot",
    "Euclid": "Euclid",
}

# Qdrant rejects requests whose JSON body exceeds 32 MiB (33554432 bytes) with a
# 400. Upserts are chunked to stay comfortably below that, leaving headroom for
# JSON structural overhead the estimate below does not model exactly.
_MAX_UPSERT_BYTES = 28 * 1024 * 1024


def _estimate_point_bytes(point: dict[str, Any]) -> int:
    """Rough serialized size of a point (vector + payload) in bytes."""
    vector = point.get("vector") or []
    n = len(vector) if isinstance(vector, (list, tuple)) else 0
    size = n * 20  # each float serializes to ~20 chars of JSON at most
    payload = point.get("payload") or {}
    try:
        size += len(json.dumps(payload, default=str, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):  # pragma: no cover - defensive
        pass
    return size + 96  # id + per-point JSON structural overhead


def _chunk_points_by_bytes(
    points: list[dict[str, Any]], max_bytes: int
) -> Iterator[list[dict[str, Any]]]:
    """Yield batches of points whose estimated size stays under ``max_bytes``.

    A single point larger than ``max_bytes`` is yielded on its own (it cannot be
    split further at this layer).
    """
    batch: list[dict[str, Any]] = []
    batch_bytes = 0
    for point in points:
        point_bytes = _estimate_point_bytes(point)
        if batch and batch_bytes + point_bytes > max_bytes:
            yield batch
            batch, batch_bytes = [], 0
        batch.append(point)
        batch_bytes += point_bytes
    if batch:
        yield batch


class QdrantDatabaseClient:
    """Persist and search points in Qdrant through the official SDK."""

    def __init__(
        self,
        *,
        url: str | None = None,
        host: str | None = None,
        port: int | None = None,
        api_key: str | None = None,
        client: Any | None = None,
    ) -> None:
        if client is None and _QdrantClient is None:
            raise ImportError("QdrantDatabaseClient requires qdrant-client")
        if client is not None:
            self._client = client
        elif url is not None:
            self._client = _QdrantClient(url=url, api_key=api_key)
        elif host is not None:
            self._client = _QdrantClient(host=host, port=port or 6333, api_key=api_key)
        else:
            raise ValueError("QdrantDatabaseClient requires 'url' or 'host'")

    # -- VectorDatabaseClient API ---------------------------------------

    def ensure_collection(
        self,
        name: str,
        *,
        vector_size: int,
        distance: str = "Cosine",
    ) -> dict[str, Any]:
        if distance not in _DISTANCE_MAP:
            raise ValueError(f"Unsupported distance: {distance}")
        if qmodels is None:  # pragma: no cover - only when client injected without SDK
            raise ImportError("qdrant-client models are not available")

        existing = self._list_collection_names()
        if name in existing:
            return {"ok": True, "collection": name, "created": False}

        self._client.create_collection(
            collection_name=name,
            vectors_config=qmodels.VectorParams(
                size=int(vector_size),
                distance=qmodels.Distance[distance.upper()],
            ),
        )
        return {"ok": True, "collection": name, "created": True}

    def upsert(self, collection: str, points: list[dict[str, Any]]) -> dict[str, Any]:
        if qmodels is None:  # pragma: no cover
            raise ImportError("qdrant-client models are not available")
        if not points:
            return {"ok": True, "collection": collection, "upserted": 0}
        first_vector = points[0].get("vector")
        if not isinstance(first_vector, list) or not first_vector:
            raise ValueError("each point must include a non-empty 'vector' list")
        self.ensure_collection(
            collection,
            vector_size=len(first_vector),
            distance="Cosine",
        )
        # Chunk the upsert so no single request exceeds Qdrant's 32 MiB body
        # limit (long transcripts can otherwise produce a >40 MB payload → 400).
        upserted = 0
        for index, batch in enumerate(_chunk_points_by_bytes(points, _MAX_UPSERT_BYTES)):
            qpoints = [
                qmodels.PointStruct(
                    id=point["id"],
                    vector=[float(component) for component in point["vector"]],
                    payload=dict(point.get("payload") or {}),
                )
                for point in batch
            ]
            try:
                self._client.upsert(collection_name=collection, points=qpoints)
            except Exception:
                _logger.error(
                    "qdrant upsert failed: collection=%s batch=%d points=%d",
                    collection,
                    index,
                    len(qpoints),
                )
                raise
            upserted += len(qpoints)
        return {"ok": True, "collection": collection, "upserted": upserted}

    def search(
        self,
        collection: str,
        *,
        vector: list[float],
        top_k: int = 10,
        filters: dict[str, Any] | None = None,
        score_threshold: float | None = None,
    ) -> list[dict[str, Any]]:
        query_filter = self._build_filter(filters)
        query_vec = [float(component) for component in vector]
        if hasattr(self._client, "query_points"):
            response = self._client.query_points(
                collection_name=collection,
                query=query_vec,
                query_filter=query_filter,
                limit=int(top_k),
                score_threshold=score_threshold,
                with_payload=True,
            )
            hits = getattr(response, "points", response)
        else:
            hits = self._client.search(
                collection_name=collection,
                query_vector=query_vec,
                query_filter=query_filter,
                limit=int(top_k),
                score_threshold=score_threshold,
                with_payload=True,
            )
        return [
            {
                "id": getattr(hit, "id", None),
                "score": float(getattr(hit, "score", 0.0)),
                "payload": dict(getattr(hit, "payload", None) or {}),
            }
            for hit in hits
        ]

    def delete(
        self,
        collection: str,
        *,
        ids: list[Any] | None = None,
        filters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if qmodels is None:  # pragma: no cover
            raise ImportError("qdrant-client models are not available")
        if ids is None and not filters:
            raise ValueError("delete requires 'ids' or 'filters'")
        if ids is not None:
            selector = qmodels.PointIdsList(points=list(ids))
        else:
            filter_obj = self._build_filter(filters)
            selector = qmodels.FilterSelector(filter=filter_obj)
        self._client.delete(collection_name=collection, points_selector=selector)
        return {"ok": True, "collection": collection}

    def scroll(
        self,
        collection: str,
        *,
        filters: dict[str, Any] | None = None,
        batch_size: int = 256,
        with_vectors: bool = False,
        with_payload: bool = True,
    ) -> list[dict[str, Any]]:
        """Return all points in ``collection`` using the client's ``scroll`` pagination."""
        if qmodels is None:  # pragma: no cover
            raise ImportError("qdrant-client models are not available")
        query_filter = self._build_filter(filters)
        limit = max(int(batch_size), 1)
        offset: Any = None
        out: list[dict[str, Any]] = []
        while True:
            records, next_offset = self._client.scroll(
                collection_name=collection,
                scroll_filter=query_filter,
                limit=limit,
                offset=offset,
                with_payload=with_payload,
                with_vectors=with_vectors,
            )
            for record in records:
                out.append(self._scroll_record_to_dict(record, with_payload=with_payload, with_vectors=with_vectors))
            if next_offset is None:
                break
            offset = next_offset
        return out

    @staticmethod
    def _scroll_record_to_dict(
        record: Any,
        *,
        with_payload: bool,
        with_vectors: bool,
    ) -> dict[str, Any]:
        row: dict[str, Any] = {"id": getattr(record, "id", None)}
        if with_payload:
            payload = getattr(record, "payload", None)
            row["payload"] = dict(payload or {})
        if with_vectors:
            vec = getattr(record, "vector", None)
            if vec is not None:
                row["vector"] = QdrantDatabaseClient._normalize_scroll_vector(vec)
        return row

    @staticmethod
    def _normalize_scroll_vector(vec: Any) -> Any:
        if isinstance(vec, dict):
            return {
                str(key): (
                    list(val)
                    if isinstance(val, (list, tuple))
                    else QdrantDatabaseClient._normalize_scroll_vector(val)
                )
                for key, val in vec.items()
            }
        if isinstance(vec, (list, tuple)):
            return [float(x) for x in vec]
        return vec

    # -- Internal helpers -----------------------------------------------

    def _list_collection_names(self) -> set[str]:
        collections = self._client.get_collections()
        items = getattr(collections, "collections", None) or []
        return {getattr(item, "name", None) for item in items if getattr(item, "name", None)}

    @staticmethod
    def _build_filter(filters: dict[str, Any] | None) -> Any:
        if not filters:
            return None
        if qmodels is None:  # pragma: no cover
            raise ImportError("qdrant-client models are not available")
        must = [
            qmodels.FieldCondition(key=key, match=qmodels.MatchValue(value=value))
            for key, value in filters.items()
        ]
        return qmodels.Filter(must=must)
