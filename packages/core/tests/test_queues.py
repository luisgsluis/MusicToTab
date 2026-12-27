from mtt_core.queues import (
    FAST_QUEUE,
    GPU_MUSCRIPTOR_QUEUE,
    GPU_SEPARATION_QUEUE,
    PUBLISH_QUEUE,
    QUALITY_QUEUE,
    stage_queue,
)


def test_stage_queue_separates_profiles_and_publication():
    assert stage_queue("fast", "separate") == FAST_QUEUE
    assert stage_queue("quality", "separate") == QUALITY_QUEUE
    assert stage_queue("quality", "publish") == PUBLISH_QUEUE
    assert stage_queue("quality", "publish", execution_target="gpu") == QUALITY_QUEUE
    assert (
        stage_queue("quality", "separate", execution_target="gpu", engine="separation")
        == GPU_SEPARATION_QUEUE
    )
    assert (
        stage_queue("quality", "preprocess", execution_target="gpu", engine="muscriptor")
        == GPU_MUSCRIPTOR_QUEUE
    )
