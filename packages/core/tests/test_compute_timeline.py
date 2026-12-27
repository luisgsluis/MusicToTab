from mtt_core.compute_timeline import (
    append_compute_event,
    compute_engine,
    compute_engine_class,
    new_compute_event,
)


def test_timeline_attaches_boot_to_commit_and_deduplicates_phase() -> None:
    params, added = append_compute_event(
        {"workflow": "separation"},
        new_compute_event(
            "job_committed",
            source="api",
            engine="separation",
            occurred_at="2026-08-27T08:00:00+00:00",
            event_id="commit",
        ),
    )
    assert added is True

    activation = new_compute_event(
        "activation_sent",
        source="compute_controller",
        boot_id="boot-1",
        engine="separation",
        occurred_at="2026-08-27T08:00:01+00:00",
        event_id="activation-1",
    )
    params, added = append_compute_event(params, activation, once_per_boot=True)
    assert added is True
    assert params["compute_boot_id"] == "boot-1"
    assert params["compute_timeline"][0]["boot_id"] == "boot-1"

    duplicate = new_compute_event(
        "activation_sent",
        source="compute_controller",
        boot_id="boot-1",
        engine="separation",
        event_id="activation-2",
    )
    params, added = append_compute_event(params, duplicate, once_per_boot=True)
    assert added is False
    assert len(params["compute_timeline"]) == 2


def test_timeline_discards_unapproved_detail_fields() -> None:
    event = new_compute_event(
        "model_ready",
        source="worker",
        engine="muscriptor",
        details={
            "model": "medium",
            "elapsed_seconds": 12.5,
            "audio_filename": "private.mp3",
            "notes": [60, 64],
        },
    )
    assert event["details"] == {"model": "medium", "elapsed_seconds": 12.5}


def test_compute_engine_uses_product_workflow() -> None:
    assert compute_engine({"workflow": "separation"}) == "separation"
    assert compute_engine({"transcription_engine": "muscriptor"}) == "muscriptor"
    assert compute_engine_class({"workflow": "separation"}) == "separation"
    assert compute_engine_class({"engine_class": "muscriptor"}) == "muscriptor"
