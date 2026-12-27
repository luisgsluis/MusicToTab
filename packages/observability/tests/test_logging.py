from observability import (
    bind_trace_id,
    clear_context,
    configure_logging,
    current_trace_id,
    new_trace_id,
)


def test_trace_id_bind_and_read():
    clear_context()
    assert current_trace_id() is None
    trace_id = new_trace_id()
    bind_trace_id(trace_id)
    assert current_trace_id() == trace_id
    clear_context()
    assert current_trace_id() is None


def test_new_trace_ids_are_unique():
    assert new_trace_id() != new_trace_id()


def test_configure_logging_smoke(capsys):
    configure_logging("test-service", "INFO")
    from observability import get_logger

    get_logger().info("hello", key="value")
    out = capsys.readouterr().out
    assert '"service": "test-service"' in out
    assert '"event": "hello"' in out
