from mtt_orchestrator.stages.postprocess import (
    READABLE_NOTE_CLEANUP,
    note_cleanup_for,
)


def test_muscriptor_piano_and_guitar_use_the_readable_profile_without_confidence_filtering():
    expected = {
        **READABLE_NOTE_CLEANUP,
        "rearticulation_confidence": 0.0,
    }
    assert note_cleanup_for("piano", "muscriptor") == expected
    assert note_cleanup_for("guitar", "muscriptor") == expected
