import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from sentrix.application.memories.daily_recaps import BuildDailyRecaps
from sentrix.domain.assistant.models import ModelReply
from sentrix.domain.media.models import Asset, AssetStatus, GpsPoint, MediaType, Observation
from sentrix.infrastructure.persistence.database import Database
from sentrix.infrastructure.persistence.repositories.assets import (
    SqliteAssetRepository,
    SqliteObservationRepository,
)
from sentrix.infrastructure.persistence.repositories.daily_recaps import SqliteDailyRecaps
from sentrix.infrastructure.persistence.repositories.deletions import SqliteDeletionRepository
from sentrix.infrastructure.persistence.repositories.photo_events import SqlitePhotoEvents


@pytest.fixture
def db(tmp_path):
    d = Database(
        tmp_path / "recaps.db",
        Path(__file__).resolve().parents[2] / "src/sentrix/infrastructure/persistence/migrations",
    )
    d.migrate()
    return d


def add(db, name, minute=0, lat=52, lon=0.1, scope="s", caption="公园散步", known=True):
    now = datetime(2024, 10, 2, 10, tzinfo=UTC) + timedelta(minutes=minute)
    if not known:
        now = now.replace(tzinfo=None)
    a = Asset(
        id=name,
        scope_id=scope,
        file_name=name + ".jpg",
        media_type=MediaType.IMAGE,
        path=str(db.path.parent / (name + ".jpg")),
        mime_type="image/jpeg",
        size_bytes=1,
        status=AssetStatus.PROCESSED,
        content_sha256=name,
        captured_at=now,
        captured_location=GpsPoint(lat, lon) if lat is not None else None,
        created_at=now,
        updated_at=now,
    )
    SqliteAssetRepository(db).add(a)
    o = Observation(
        id="obs_" + name,
        scope_id=scope,
        asset_id=name,
        source_type="import",
        captured_at=now,
        confidence=0.7,
        caption=caption,
        created_at=now,
        updated_at=now,
    )
    SqliteObservationRepository(db).add(o)
    return o


class Model:
    def __init__(self, hook=None, fail=False):
        self.calls = 0
        self.hook = hook
        self.fail = fail

    def complete(self, messages, tools):
        self.calls += 1
        if self.hook:
            self.hook()
        if self.fail:
            raise RuntimeError("model down")
        evidence = json.loads(messages[1].content)
        assert all("asset_id" in x and "observation_id" in x for x in evidence["sources"])
        return ModelReply(content='{"title":"公园记录","summary":"当天照片记录了公园散步。"}')


def test_close_photos_merge_despite_different_descriptions(db):
    repo = SqlitePhotoEvents(db)
    a = add(db, "a", caption="观察海报")
    b = add(db, "b", 20, caption="喝咖啡")
    event = repo.assign(a)
    assert repo.assign(b) == event
    assert repo.assign(a) == event
    with db.connect() as c:
        m = json.loads(
            c.execute("select source_metadata_json from events where id=?", (event,)).fetchone()[0]
        )
        assert m["source_asset_ids"] == ["a", "b"]


def test_time_distance_scope_and_max_span_split(db):
    repo = SqlitePhotoEvents(db)
    first = repo.assign(add(db, "a"))
    assert repo.assign(add(db, "far", 5, lon=0.2)) != first
    assert repo.assign(add(db, "late", 31)) != first
    assert repo.assign(add(db, "other", 10, scope="other")) != first
    span_event = repo.assign(add(db, "span_start", scope="span"))
    for minute in [20, 40, 60, 80, 100, 120]:
        assert repo.assign(add(db, "x" + str(minute), minute, scope="span")) == span_event
    assert repo.assign(add(db, "over", 140, scope="span")) != span_event


def test_unknown_time_zone_and_missing_gps_do_not_guess(db):
    r = SqlitePhotoEvents(db)
    a = r.assign(add(db, "a"))
    assert r.assign(add(db, "unknown", 5, known=False)) != a
    assert r.assign(add(db, "nogps", 5, lat=None)) != a


def test_anchor_does_not_drift_with_adjacent_positions(db):
    r = SqlitePhotoEvents(db)
    a = r.assign(add(db, "a"))
    assert r.assign(add(db, "b", 5, lon=0.102)) == a
    assert r.assign(add(db, "c", 10, lon=0.104)) != a


def test_recap_build_idempotence_sources_and_restart(db):
    events = SqlitePhotoEvents(db)
    events.assign(add(db, "a"))
    events.assign(add(db, "b", 10))
    model = Model()
    r = SqliteDailyRecaps(db)
    assert BuildDailyRecaps(r, model).execute("s")["completed"] == 1
    result = r.valid("s")[0]
    assert result["source_asset_ids"] == ["a", "b"]
    assert len(result["source_event_ids"]) == 1
    assert BuildDailyRecaps(r, model).execute("s")["completed"] == 0
    assert model.calls == 1
    restored = Database(db.path, db.migrations_dir)
    assert SqliteDailyRecaps(restored).valid("s")[0]["id"] == result["id"]


def test_no_caption_has_no_model_call_and_no_fake_recap(db):
    SqlitePhotoEvents(db).assign(add(db, "a", caption=""))
    m = Model()
    r = SqliteDailyRecaps(db)
    assert BuildDailyRecaps(r, m).execute("s")["failed"] == 1
    assert m.calls == 0
    assert r.valid("s") == []


def test_failed_model_retries_are_persistent_and_bounded(db):
    SqlitePhotoEvents(db).assign(add(db, "a"))
    m = Model(fail=True)
    r = SqliteDailyRecaps(db)
    b = BuildDailyRecaps(r, m)
    for _ in range(4):
        b.execute("s")
    assert m.calls == 3
    assert r.valid("s") == []


def test_new_evidence_during_generation_cannot_publish_old_recap(db):
    SqlitePhotoEvents(db).assign(add(db, "a"))
    r = SqliteDailyRecaps(db)
    b = BuildDailyRecaps(r, Model(hook=lambda: add(db, "b", 10)))
    assert b.execute("s")["failed"] == 1
    assert r.valid("s") == []
    assert BuildDailyRecaps(r, Model()).execute("s")["completed"] == 1


def test_deleted_evidence_invalidates_recap_immediately(db):
    SqlitePhotoEvents(db).assign(add(db, "a"))
    r = SqliteDailyRecaps(db)
    BuildDailyRecaps(r, Model()).execute("s")
    assert r.valid("s")
    SqliteDeletionRepository(db).request("a", "s")
    assert r.valid("s") == []


def test_claim_and_failure_are_fenced_against_duplicate_workers(db):
    SqlitePhotoEvents(db).assign(add(db, "a"))
    r = SqliteDailyRecaps(db)
    r.queue("s")
    a = r.pending("s")[0]
    b = dict(a)
    assert r.start(a)
    assert not r.start(b)
    assert r.publish(a, "记录", "公园散步", "test")
    r.fail(a, "late failure")
    assert r.valid("s")[0]["summary"] == "公园散步"


def test_busy_day_batches_all_sources_without_silent_truncation(db):
    for i in range(35):
        add(db, "busy" + str(i), caption=("公园散步" * 150) + str(i))
    prompts = []

    class BatchModel:
        def complete(self, messages, tools):
            payload = json.loads(messages[1].content)
            assert len(messages[1].content) < 6500
            prompts.append(payload)
            return ModelReply(content='{"title":"照片回顾","summary":"照片记录了公园散步。"}')

    repo = SqliteDailyRecaps(db)
    assert BuildDailyRecaps(repo, BatchModel()).execute("s")["completed"] == 1
    seen = {s["asset_id"] for p in prompts for s in p["sources"] if "asset_id" in s}
    assert seen == {"busy" + str(i) for i in range(35)}
    assert len(prompts) > 1
    with db.connect() as c:
        assert c.execute("SELECT count(*) FROM daily_recap_calls").fetchone()[0] == len(prompts)


def test_scope_pause_blocks_recap_publication(db):
    add(db, "a")
    repo = SqliteDailyRecaps(db)

    def pause():
        with db.connect() as c, c:
            c.execute(
                "INSERT INTO media_scope_epochs(scope_id,generation,paused,updated_at) VALUES('s',1,1,?)",
                (datetime.now(UTC).isoformat(),),
            )

    assert BuildDailyRecaps(repo, Model(hook=pause)).execute("s")["failed"] == 1
    assert repo.valid("s") == []


def test_crashed_claim_recovers_and_old_attempt_cannot_overwrite(db):
    add(db, "a")
    repo = SqliteDailyRecaps(db)
    repo.queue("s")
    old = repo.pending("s")[0]
    assert repo.start(old)
    with db.connect() as c, c:
        c.execute("UPDATE daily_recaps SET updated_at='2000-01-01T00:00:00+00:00'")
    reopened = SqliteDailyRecaps(Database(db.path, db.migrations_dir))
    new = reopened.pending("s")[0]
    assert reopened.start(new)
    assert new["attempts"] == 2
    assert reopened.publish(new, "新的回顾", "公园散步", "test")
    assert not repo.publish(old, "旧的回顾", "不应覆盖", "test")
    repo.fail(old, "old worker failure")
    assert reopened.valid("s")[0]["title"] == "新的回顾"


def test_recap_explicit_plain_fields_are_preserved():
    from sentrix.application.memories.daily_recaps import parse_recap

    assert parse_recap("title: 公园回顾\nsummary: 记录“公园读书”，没有猜测地面材质。") == (
        "公园回顾",
        "记录“公园读书”，没有猜测地面材质。",
    )


@pytest.mark.parametrize("raw", ["[]", "null", "{}", '{"title":"a","summary":"未转义"引号"}', "一些描述"])
def test_bad_recap_is_not_guessed_or_published(raw):
    from sentrix.application.memories.daily_recaps import parse_recap

    with pytest.raises(ValueError):
        parse_recap(raw)


def test_native_schema_and_bounded_format_retry(db):
    add(db, "schema")

    class Structured:
        calls = 0

        def complete_structured(self, messages, tools, *, response_format, chat_template_kwargs=None):
            self.calls += 1
            assert response_format["json_schema"]["strict"]
            return ModelReply(
                content='{"title":"坏格式"}' if self.calls == 1 else '{"title":"公园","summary":"公园散步。"}'
            )

    model = Structured()
    assert BuildDailyRecaps(SqliteDailyRecaps(db), model).execute("s")["completed"] == 1
    assert model.calls == 2


def test_finalize_preserves_complete_event_revision(db):
    from sentrix.application.memories.summarize_event import SummarizeEvent
    from sentrix.infrastructure.persistence.repositories.events import SqliteEventRepository

    events = SqliteEventRepository(db)
    eid = SqlitePhotoEvents(db).assign(add(db, "event_done"))
    done = events.apply_summary(
        eid, title="公园散步", summary="公园活动。", activity="散步", event_type="活动"
    )
    model = Model(fail=True)
    summarizer = SummarizeEvent(
        events=events,
        observations=SqliteObservationRepository(db),
        assets=SqliteAssetRepository(db),
        model=model,
    )
    assert summarizer.execute_if_pending(eid).revision == done.revision
    assert model.calls == 0


def test_revision_only_event_refresh_preserves_recap_but_content_change_invalidates(db):
    from sentrix.infrastructure.persistence.repositories.events import SqliteEventRepository

    eid = SqlitePhotoEvents(db).assign(add(db, "revision_only"))
    repo = SqliteDailyRecaps(db)
    model = Model()
    BuildDailyRecaps(repo, model).execute("s")
    with db.connect() as c, c:
        c.execute("UPDATE events SET revision=revision+1 WHERE id=?", (eid,))
    assert repo.valid("s")
    assert BuildDailyRecaps(repo, model).execute("s")["completed"] == 0
    assert model.calls == 1
    SqliteEventRepository(db).apply_summary(
        eid, title="新标题", summary="新的事件信息", activity="活动", event_type="事件"
    )
    assert repo.valid("s") == []
