"""Persistent recap jobs; every read/publication checks current authoritative evidence."""

import hashlib
import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sentrix.domain.assistant.models import ChatMessage, ModelReply
from sentrix.infrastructure.persistence.database import Database


class SqliteDailyRecaps:
    def __init__(self, database: Database) -> None:
        self.db = database

    def snapshot(self, scope_id: str, day: str) -> dict[str, Any]:
        with self.db.connect() as c:
            rows = c.execute(
                """SELECT a.id asset_id,a.captured_at,a.deletion_generation,
                o.id observation_id,o.revision observation_revision,o.caption,o.activity,o.place,o.ocr_text,
                e.id event_id,e.revision event_revision,e.title event_title,
                e.summary event_summary,e.event_type
                FROM readable_assets a LEFT JOIN readable_observations o ON o.asset_id=a.id
                LEFT JOIN readable_event_observations eo ON eo.observation_id=o.id
                LEFT JOIN readable_events e ON e.id=eo.event_id AND e.status='active'
                WHERE a.scope_id=? AND a.media_type='image' AND a.parent_asset_id IS NULL
                AND a.derived_kind IS NULL AND substr(a.captured_at,1,10)=?
                ORDER BY a.captured_at,a.id,o.id,e.id""",
                (scope_id, day),
            ).fetchall()
            epoch = c.execute(
                "SELECT generation,paused FROM media_scope_epochs WHERE scope_id=?", (scope_id,)
            ).fetchone()
        data = {
            "scope_id": scope_id,
            "local_date": day,
            "sources": [dict(r) for r in rows],
            "scope_generation": epoch[0] if epoch else 0,
            "scope_paused": bool(epoch[1]) if epoch else False,
        }
        return data

    @staticmethod
    def fingerprint(snapshot: dict[str, Any]) -> str:
        meaningful = dict(
            snapshot,
            sources=[{k: v for k, v in row.items() if k != "event_revision"} for row in snapshot["sources"]],
        )
        return hashlib.sha256(
            json.dumps(meaningful, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        ).hexdigest()

    def queue(self, scope_id: str) -> int:
        with self.db.connect() as c:
            days = [
                r[0]
                for r in c.execute(
                    "SELECT DISTINCT substr(captured_at,1,10) FROM readable_assets WHERE scope_id=? "
                    "AND media_type='image' AND parent_asset_id IS NULL AND derived_kind IS NULL AND "
                    "captured_at IS NOT NULL ORDER BY 1",
                    (scope_id,),
                )
            ]
        count = 0
        for day in days:
            with self.db.write_transaction() as c:
                evidence = self.snapshot(scope_id, day)
                if evidence["scope_paused"]:
                    continue
                fp = self.fingerprint(evidence)
                old = c.execute(
                    "SELECT * FROM daily_recaps WHERE scope_id=? AND local_date=?", (scope_id, day)
                ).fetchone()
                if (
                    old
                    and old["status"] == "completed"
                    and self.fingerprint(json.loads(old["evidence_json"])) == fp
                ):
                    if old["evidence_fingerprint"] != fp:
                        c.execute(
                            "UPDATE daily_recaps SET evidence_fingerprint=?,evidence_json=?,"
                            "generation=generation+1 WHERE id=? AND status='completed'",
                            (fp, json.dumps(evidence, ensure_ascii=False), old["id"]),
                        )
                    continue
                if old and old["evidence_fingerprint"] == fp:
                    continue
                now = datetime.now(UTC).isoformat()
                payload = json.dumps(evidence, ensure_ascii=False)
                if old:
                    changed = old["evidence_fingerprint"] != fp
                    c.execute(
                        "UPDATE daily_recaps SET "
                        "evidence_fingerprint=?,evidence_json=?,generation=generation+?,status='pending',title='',summary='',error='',attempts=CASE"
                        " WHEN ? THEN 0 ELSE attempts END,updated_at=? WHERE id=?",
                        (fp, payload, int(changed), int(changed), now, old["id"]),
                    )
                else:
                    c.execute(
                        "INSERT INTO "
                        "daily_recaps(id,scope_id,local_date,evidence_fingerprint,evidence_json,created_at,updated_at)"
                        " VALUES(?,?,?,?,?,?,?)",
                        ("recap_" + uuid.uuid4().hex[:12], scope_id, day, fp, payload, now, now),
                    )
                count += 1
        return count

    def pending(self, scope_id: str) -> list[dict[str, Any]]:
        with self.db.connect() as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM daily_recaps WHERE scope_id=? AND status IN "
                    "('pending','running','failed') AND attempts<3 ORDER BY local_date",
                    (scope_id,),
                )
            ]

    def start(self, job: dict[str, Any]) -> bool:
        now = datetime.now(UTC)
        with self.db.write_transaction() as c:
            changed = c.execute(
                "UPDATE daily_recaps SET status='running',attempts=attempts+1,updated_at=? "
                "WHERE id=? AND generation=? AND evidence_fingerprint=? AND attempts<3 "
                "AND (status IN ('pending','failed') OR (status='running' AND updated_at<?))",
                (
                    now.isoformat(),
                    job["id"],
                    job["generation"],
                    job["evidence_fingerprint"],
                    (now - timedelta(minutes=10)).isoformat(),
                ),
            ).rowcount
            if changed:
                job["attempts"] = c.execute(
                    "SELECT attempts FROM daily_recaps WHERE id=?", (job["id"],)
                ).fetchone()[0]
            return bool(changed)

    def publish(self, job: dict[str, Any], title: str, summary: str, model: str) -> bool:
        with self.db.write_transaction() as c:
            current = self.snapshot(job["scope_id"], job["local_date"])
            if current["scope_paused"]:
                return False
            if self.fingerprint(current) != job["evidence_fingerprint"]:
                c.execute(
                    "UPDATE daily_recaps SET "
                    "status='pending',generation=generation+1,attempts=0,title='',summary='',evidence_fingerprint=?,evidence_json=?,error='evidence_changed'"
                    " WHERE id=? AND generation=? AND attempts=?",
                    (
                        self.fingerprint(current),
                        json.dumps(current, ensure_ascii=False),
                        job["id"],
                        job["generation"],
                        job["attempts"],
                    ),
                )
                return False
            return bool(
                c.execute(
                    "UPDATE daily_recaps SET "
                    "status='completed',title=?,summary=?,model_name=?,error='',updated_at=? WHERE "
                    "id=? AND generation=? AND evidence_fingerprint=? AND status='running' AND "
                    "attempts=?",
                    (
                        title,
                        summary,
                        model,
                        datetime.now(UTC).isoformat(),
                        job["id"],
                        job["generation"],
                        job["evidence_fingerprint"],
                        job["attempts"],
                    ),
                ).rowcount
            )

    def fail(self, job: dict[str, Any], error: str) -> None:
        with self.db.connect() as c, c:
            c.execute(
                "UPDATE daily_recaps SET status='failed',title='',summary='',error=?,updated_at=? "
                "WHERE id=? AND generation=? AND attempts=? AND status='running'",
                (error[:1000], datetime.now(UTC).isoformat(), job["id"], job["generation"], job["attempts"]),
            )

    def valid(self, scope_id: str, *, days: set[str] | None = None, limit: int = 31) -> list[dict[str, Any]]:
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT * FROM daily_recaps WHERE scope_id=? AND status='completed' ORDER BY "
                "local_date DESC LIMIT ?",
                (scope_id, max(limit, 10000) if days else limit),
            ).fetchall()
        out = []
        for row in rows:
            r = dict(row)
            if days is not None and r["local_date"] not in days:
                continue
            snap = self.snapshot(scope_id, r["local_date"])
            current_fp = self.fingerprint(snap)
            if current_fp != r["evidence_fingerprint"] and current_fp != self.fingerprint(
                json.loads(r["evidence_json"])
            ):
                continue
            sources = snap["sources"]
            r.pop("evidence_json", None)
            r["source_asset_ids"] = sorted({s["asset_id"] for s in sources})
            r["source_observation_ids"] = sorted(
                {s["observation_id"] for s in sources if s["observation_id"]}
            )
            r["source_event_ids"] = sorted({s["event_id"] for s in sources if s["event_id"]})
            r["missing_caption_count"] = len({s["asset_id"] for s in sources if not s["caption"]})
            out.append(r)
            if len(out) >= limit:
                break
        return out

    def related(self, scope_id: str, asset_ids: list[str]) -> list[dict[str, Any]]:
        if not asset_ids:
            return []
        with self.db.connect() as c:
            placeholders = ",".join("?" for _ in asset_ids)
            days = {
                r[0]
                for r in c.execute(
                    f"SELECT DISTINCT substr(captured_at,1,10) FROM readable_assets WHERE scope_id=? "
                    f"AND id IN ({placeholders}) AND captured_at IS NOT NULL",
                    (scope_id, *asset_ids),
                )
            }
        return self.valid(scope_id, days=days, limit=2)

    def record_call(
        self, job: dict[str, Any], messages: Sequence[ChatMessage], reply: ModelReply, elapsed: float
    ) -> None:
        with self.db.connect() as c, c:
            c.execute(
                "INSERT INTO daily_recap_calls(recap_id,generation,attempt,elapsed_seconds,"
                "prompt_tokens,completion_tokens,prompt_json,raw_output,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    job["id"],
                    job["generation"],
                    job["attempts"],
                    elapsed,
                    reply.prompt_tokens,
                    reply.completion_tokens,
                    json.dumps(
                        [{"role": m.role.value, "content": m.content} for m in messages], ensure_ascii=False
                    ),
                    reply.content,
                    datetime.now(UTC).isoformat(),
                ),
            )

    def due_scopes(self) -> list[str]:
        now = datetime.now(UTC)
        with self.db.connect() as c:
            return [
                r[0]
                for r in c.execute(
                    "SELECT DISTINCT scope_id FROM daily_recaps WHERE attempts<3 AND "
                    "(status='pending' OR (status='failed' AND updated_at<?) OR (status='running' AND"
                    " updated_at<?))",
                    ((now - timedelta(seconds=30)).isoformat(), (now - timedelta(minutes=10)).isoformat()),
                )
            ]
