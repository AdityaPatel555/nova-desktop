"""Unit tests for IPC dispatcher methods, events, and errors."""

from nova.ipc.dispatcher import IpcDispatcher
from nova.ipc.protocol import ErrorCode, ErrorEnvelope, EventEnvelope, OllamaStatus, RequestEnvelope, ResponseEnvelope


def _healthy_ollama() -> OllamaStatus:
    return OllamaStatus(
        reachable=True,
        base_url="http://localhost:11434",
        target_model="qwen3.5:9b",
        target_model_installed=True,
        installed_models=["qwen3.5:9b", "gemma3:4b"],
    )


def _unreachable_ollama() -> OllamaStatus:
    return OllamaStatus(
        reachable=False,
        base_url="http://localhost:11434",
        target_model="qwen3.5:9b",
        target_model_installed=False,
        error="Connection refused",
    )


def test_handshake_succeeds() -> None:
    dispatcher = IpcDispatcher(ollama_checker=_healthy_ollama)
    res = dispatcher.dispatch(
        RequestEnvelope(
            protocol_version="1.0",
            id="req_hs",
            method="system.handshake",
            params={"client_name": "nova-desktop", "client_version": "0.1.0", "supported_versions": ["1.0"]},
        )
    )
    assert isinstance(res, ResponseEnvelope)
    assert res.id == "req_hs"
    assert res.result["protocol_version"] == "1.0"
    assert "agent.echo" in res.result["methods"]


def test_handshake_rejects_incompatible_client_versions() -> None:
    dispatcher = IpcDispatcher(ollama_checker=_healthy_ollama)
    res = dispatcher.dispatch(
        RequestEnvelope(
            protocol_version="1.0",
            id="req_hs_bad",
            method="system.handshake",
            params={"supported_versions": ["2.0"]},
        )
    )
    assert isinstance(res, ErrorEnvelope)
    assert res.error.code == ErrorCode.UNSUPPORTED_PROTOCOL_VERSION


def test_health_reports_healthy_and_degraded() -> None:
    healthy_disp = IpcDispatcher(ollama_checker=_healthy_ollama)
    healthy_res = healthy_disp.dispatch(RequestEnvelope(protocol_version="1.0", id="req_h1", method="system.health"))
    assert isinstance(healthy_res, ResponseEnvelope)
    assert healthy_res.result["status"] == "healthy"
    assert healthy_res.result["ollama"]["target_model_installed"] is True

    degraded_disp = IpcDispatcher(ollama_checker=_unreachable_ollama)
    degraded_res = degraded_disp.dispatch(RequestEnvelope(protocol_version="1.0", id="req_h2", method="service.health"))
    assert isinstance(degraded_res, ResponseEnvelope)
    assert degraded_res.result["status"] == "degraded"
    assert degraded_res.result["ollama"]["reachable"] is False


def test_echo_emits_event_and_returns_correlation() -> None:
    events: list[EventEnvelope] = []
    dispatcher = IpcDispatcher(emit_event=events.append, ollama_checker=_healthy_ollama)
    res = dispatcher.dispatch(
        RequestEnvelope(
            protocol_version="1.0",
            id="req_echo",
            method="agent.echo",
            params={"message": "ping NOVA", "emit_event": True},
        )
    )
    assert isinstance(res, ResponseEnvelope)
    assert res.result["echo"] == "ping NOVA"
    assert res.result["correlation_id"] == "req_echo"
    assert len(events) == 1
    assert events[0].event == "agent.event"
    assert events[0].correlation_id == "req_echo"


def test_echo_rejects_empty_message() -> None:
    dispatcher = IpcDispatcher(ollama_checker=_healthy_ollama)
    res = dispatcher.dispatch(
        RequestEnvelope(
            protocol_version="1.0",
            id="req_empty",
            method="agent.echo",
            params={"message": ""},
        )
    )
    assert isinstance(res, ErrorEnvelope)
    assert res.error.code == ErrorCode.INVALID_PARAMS


def test_unknown_method_returns_method_not_found() -> None:
    dispatcher = IpcDispatcher(ollama_checker=_healthy_ollama)
    res = dispatcher.dispatch(RequestEnvelope(protocol_version="1.0", id="req_unk", method="unknown.op"))
    assert isinstance(res, ErrorEnvelope)
    assert res.error.code == ErrorCode.METHOD_NOT_FOUND


def test_shutdown_emits_event_and_blocks_subsequent_requests() -> None:
    events: list[EventEnvelope] = []
    dispatcher = IpcDispatcher(emit_event=events.append, ollama_checker=_healthy_ollama)
    res = dispatcher.dispatch(
        RequestEnvelope(protocol_version="1.0", id="req_sd", method="system.shutdown", params={"reason": "test"})
    )
    assert isinstance(res, ResponseEnvelope)
    assert res.result["accepted"] is True
    assert dispatcher.shutdown_requested is True
    assert events[-1].event == "service.shutting_down"

    after = dispatcher.dispatch(RequestEnvelope(protocol_version="1.0", id="req_after", method="agent.echo", params={"message": "hi"}))
    assert isinstance(after, ErrorEnvelope)
    assert after.error.code == ErrorCode.SHUTTING_DOWN
