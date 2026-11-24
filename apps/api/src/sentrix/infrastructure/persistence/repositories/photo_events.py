"""Transactional photo grouping; source observations stay authoritative."""

import json
import uuid
from datetime import UTC, datetime

from sentrix.domain.media.models import Observation
from sentrix.domain.memories.spacetime import PhotoEventPolicy
from sentrix.infrastructure.persistence.database import Database
from sentrix.infrastructure.persistence.repositories.asset_places import SqliteAssetPlaceRepository
from sentrix.infrastructure.persistence.repositories.assets import SqliteAssetRepository
from sentrix.infrastructure.persistence.repositories.events import SqliteEventRepository


class SqlitePhotoEvents:
    def __init__(self, database: Database, policy: PhotoEventPolicy | None = None) -> None:
        self.db = database
        self.policy = policy or PhotoEventPolicy()

    def assign(self, observation: Observation) -> str:
        with self.db.asset_commit(observation.asset_id):
            return self._assign(observation)

    def _assign(self, observation: Observation) -> str:
        asset = SqliteAssetRepository(self.db).get(observation.asset_id)
        if asset is None:
            raise KeyError(observation.asset_id)
        captured = asset.captured_at or observation.captured_at
        gps = asset.captured_location
        zone = "unknown" if captured is None or captured.utcoffset() is None else str(captured.utcoffset())
        events = SqliteEventRepository(self.db)
        winner = None
        with self.db.connect() as c:
            existing = c.execute(
                "SELECT event_id FROM readable_event_observations WHERE observation_id=?", (observation.id,)
            ).fetchone()
            if existing:
                return str(existing["event_id"])
            if captured is not None and gps is not None:
                for event in events.list_active(asset.scope_id, limit=100000):
                    meta = event.source_metadata
                    if meta.get("grouping_strategy") != "spacetime-v1" or meta.get("timezone_group") != zone:
                        continue
                    manual = c.execute(
                        "SELECT 1 FROM memory_corrections WHERE target_kind='event' AND target_id=? "
                        "AND status NOT IN ('failed','cancelled') LIMIT 1",
                        (event.id,),
                    ).fetchone()
                    if manual or event.time_start is None or event.time_end is None:
                        continue
                    ref = meta.get("anchor_gps")
                    if not isinstance(ref, list) or len(ref) != 2:
                        continue
                    if self.policy.accepts(
                        captured=captured,
                        start=event.time_start,
                        end=event.time_end,
                        latitude=gps.latitude,
                        longitude=gps.longitude,
                        anchor_latitude=ref[0],
                        anchor_longitude=ref[1],
                    ):
                        gap = min(
                            abs((captured - event.time_start).total_seconds()),
                            abs((captured - event.time_end).total_seconds()),
                        )
                        if winner is None or (gap, event.id) < winner[0]:
                            winner = ((gap, event.id), event)
        place = SqliteAssetPlaceRepository(self.db).get(asset.id)
        metadata = {
            "grouping_strategy": "spacetime-v1",
            "gap_minutes": self.policy.gap_minutes,
            "radius_m": self.policy.radius_m,
            "max_span_minutes": self.policy.max_span_minutes,
            "timezone_group": zone,
            "anchor_gps": [gps.latitude, gps.longitude] if gps else None,
            "missing_metadata": captured is None or gps is None,
        }
        if winner is None:
            event = events.create(
                event_id="evt_" + uuid.uuid4().hex[:12],
                scope_id=asset.scope_id,
                time_start=captured,
                time_end=captured,
                place=place.display() if place else observation.place,
                admin_district=place.admin.district if place else "",
                activity=observation.activity,
                summary=observation.caption,
                confidence=observation.confidence,
                aggregation_score=1,
                aggregation_breakdown=metadata,
            )
            events.attach(event.id, observation.id)
        else:
            event = winner[1]
            metadata = dict(event.source_metadata)
            events.attach(event.id, observation.id)
            events.fold_observation(
                event.id,
                time_start=captured,
                time_end=captured,
                place=event.place,
                admin_district=event.admin_district,
                activity=observation.activity,
                summary=observation.caption,
                confidence=observation.confidence,
                aggregation_score=1,
                aggregation_breakdown=metadata,
            )
        with self.db.connect() as c, c:
            members = c.execute(
                "SELECT o.id,o.asset_id FROM readable_event_observations eo JOIN "
                "readable_observations o ON o.id=eo.observation_id WHERE eo.event_id=? ORDER BY o.id",
                (event.id,),
            ).fetchall()
            metadata["source_asset_ids"] = sorted({r["asset_id"] for r in members})
            metadata["source_observation_ids"] = [r["id"] for r in members]
            c.execute(
                "UPDATE events SET "
                "title='待总结事件',summary='',source_metadata_json=?,revision=revision+1,updated_at=? "
                "WHERE id=?",
                (json.dumps(metadata, ensure_ascii=False), datetime.now(UTC).isoformat(), event.id),
            )
        return event.id
