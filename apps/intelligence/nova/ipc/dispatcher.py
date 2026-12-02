"""IPC method dispatcher for NOVA intelligence service."""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

from pydantic import ValidationError

from nova import __version__
from nova.agent.engine import AgentBusyError, AgentEngine, EmergencyStopError
from nova.chat.service import ChatService, ConversationBusyError
from nova.ipc.parser import IpcProtocolError
from nova.ipc.protocol import (
    PROTOCOL_VERSION,
    AgentAuthorizeParams,
    AgentCancelParams,
    AgentEmergencyStopParams,
    AgentGetParams,
    AgentListParams,
    AgentSubmitParams,
    ConversationCancelParams,
    ConversationCreateParams,
    ConversationDeleteParams,
    ConversationGetParams,
    ConversationListParams,
    ConversationRenameParams,
    ConversationSubmitParams,
    EchoParams,
    EchoResult,
    ErrorCode,
    ErrorDetail,
    ErrorEnvelope,
    EventEnvelope,
    HandshakeParams,
    HandshakeResult,
    HealthResult,
    ModelsInspectParams,
    OllamaStatus,
    RequestEnvelope,
    ResponseEnvelope,
    SettingsUpdateParams,
    ShutdownParams,
    ShutdownResult,
    VoiceAudioTestParams,
    VoiceInputConfigureParams,
    VoiceOutputConfigureParams,
    VoiceRecordingCancelParams,
    VoiceRecordingStartParams,
    VoiceRecordingStopParams,
    VoiceSpeechSpeakParams,
    VoiceSpeechStopParams,
    VoiceTranscriptionCancelParams,
    VoiceWakeWordConfigureParams,
    WorkspaceSyncRootsParams,
)
from nova.models.ollama import OllamaProvider, check_ollama_availability
from nova.models.provider import ModelProvider
from nova.security.policy import WorkspaceBoundaryError
from nova.storage.agent_ledger import AgentLedgerRepository, TaskNotFoundError
from nova.storage.database import DatabaseUnavailableError
from nova.storage.keyring_dpapi import EncryptionKeyError
from nova.storage.repository import ConversationNotFoundError, NovaRepository
from nova.voice.audio_devices import AudioDeviceError
from nova.voice.service import VoiceService
from nova.voice.state_machine import VoiceTransitionError
from nova.voice.stt import SttError
from nova.voice.tts import TtsError
from nova.voice.wake_word import WakeWordUnavailableError

logger = logging.getLogger("nova.ipc")

EventEmitter = Callable[[EventEnvelope], None]
OllamaChecker = Callable[[], OllamaStatus]

SUPPORTED_METHODS = [
    "system.handshake",
    "system.health",
    "agent.echo",
    "system.shutdown",
    "conversation.list",
    "conversation.create",
    "conversation.get",
    "conversation.rename",
    "conversation.delete",
    "conversation.submit",
    "conversation.cancel",
    "settings.get",
    "settings.update",
    "models.inspect",
    "agent.submit",
    "agent.cancel",
    "agent.get",
    "agent.list",
    "agent.authorize",
    "agent.emergency_stop",
    "tools.list",
    "workspace.sync_roots",
    "workspace.get_roots",
    "voice.devices.list",
    "voice.input.configure",
    "voice.output.configure",
    "voice.recording.start",
    "voice.recording.stop",
    "voice.recording.cancel",
    "voice.transcription.cancel",
    "voice.speech.speak",
    "voice.speech.stop",
    "voice.wake_word.configure",
    "voice.status.get",
    "voice.audio.test",
]

METHOD_ALIASES = {
    "service.health": "system.health",
    "service.shutdown": "system.shutdown",
}


class IpcDispatcher:
    """Dispatches validated IPC requests to M1 and M2 handlers."""

    def __init__(
        self,
        *,
        emit_event: EventEmitter | None = None,
        ollama_checker: OllamaChecker | None = None,
        repo: NovaRepository | None = None,
        ledger: AgentLedgerRepository | None = None,
        provider: ModelProvider | None = None,
        db_error: tuple[str, str] | None = None,
        start_monotonic: float | None = None,
        use_host_broker: bool = False,
        voice_service: VoiceService | None = None,
    ) -> None:
        self._emit_event = emit_event
        self._ollama_checker = ollama_checker
        self._repo = repo
        self._ledger = ledger or (AgentLedgerRepository(repo._db) if repo is not None else None)  # type: ignore[attr-defined]
        self._provider: ModelProvider = provider or OllamaProvider()
        self._db_error = db_error
        self._start_monotonic = start_monotonic if start_monotonic is not None else time.monotonic()
        self._sequence = 0
        self._seq_lock = threading.Lock()
        self.shutdown_requested = False
        self._chat_service: ChatService | None = (
            ChatService(
                repo=self._repo,
                provider=self._provider,
                emit_event=self._emit_chat_event,
            )
            if self._repo is not None
            else None
        )
        self._agent_engine: AgentEngine | None = (
            AgentEngine(
                repo=self._repo,
                ledger=self._ledger,
                provider=self._provider,
                emit_event=self._emit_chat_event,
                use_host_broker=use_host_broker,
            )
            if self._repo is not None and self._ledger is not None
            else None
        )
        self._voice_service: VoiceService | None = voice_service or (
            VoiceService(
                repo=self._repo,
                emit_event=self._emit_chat_event,
                chat_service=self._chat_service,
                agent_engine=self._agent_engine,
            )
            if self._repo is not None and self._chat_service is not None and self._agent_engine is not None
            else None
        )

    def set_storage_error(self, code: str, message: str) -> None:
        self._db_error = (code, message)

    def _emit_chat_event(
        self,
        event: str,
        payload: dict[str, Any],
        correlation_id: str | None,
    ) -> EventEnvelope:
        env = self.emit(event, payload, correlation_id=correlation_id)
        if self._voice_service is not None and event in (
            "conversation.completed",
            "conversation.failed",
            "conversation.cancelled",
            "task.completed",
            "task.failed",
            "task.cancelled",
        ):
            try:
                self._voice_service.handle_service_event_for_voice(event, payload, correlation_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Voice terminal bridge failed for %s: %s", event, exc)
        return env

    def next_sequence(self) -> int:
        with self._seq_lock:
            self._sequence += 1
            return self._sequence

    def emit(
        self,
        event: str,
        payload: dict[str, Any] | None = None,
        *,
        correlation_id: str | None = None,
    ) -> EventEnvelope:
        envelope = EventEnvelope(
            protocol_version=PROTOCOL_VERSION,
            event=event,
            sequence=self.next_sequence(),
            correlation_id=correlation_id,
            payload=payload or {},
        )
        if self._emit_event is not None:
            self._emit_event(envelope)
        return envelope

    def shutdown_services(self) -> None:
        if self._voice_service is not None:
            self._voice_service.shutdown_and_wait()
        if self._chat_service is not None:
            self._chat_service.cancel_all_and_wait()
        if self._agent_engine is not None:
            self._agent_engine.cancel_all_and_wait()

    def dispatch(self, request: RequestEnvelope) -> ResponseEnvelope | ErrorEnvelope:
        """Dispatch a validated RequestEnvelope and return ResponseEnvelope or ErrorEnvelope."""
        canonical_method = METHOD_ALIASES.get(request.method, request.method)

        if self.shutdown_requested and canonical_method != "system.shutdown":
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.SHUTTING_DOWN,
                    message="Service is shutting down and cannot accept new requests.",
                    retryable=False,
                ),
            )

        handlers = {
            "system.handshake": self._handle_handshake,
            "system.health": self._handle_health,
            "agent.echo": self._handle_echo,
            "system.shutdown": self._handle_shutdown,
            "conversation.list": self._handle_conversation_list,
            "conversation.create": self._handle_conversation_create,
            "conversation.get": self._handle_conversation_get,
            "conversation.rename": self._handle_conversation_rename,
            "conversation.delete": self._handle_conversation_delete,
            "conversation.submit": self._handle_conversation_submit,
            "conversation.cancel": self._handle_conversation_cancel,
            "settings.get": self._handle_settings_get,
            "settings.update": self._handle_settings_update,
            "models.inspect": self._handle_models_inspect,
            "agent.submit": self._handle_agent_submit,
            "agent.cancel": self._handle_agent_cancel,
            "agent.get": self._handle_agent_get,
            "agent.list": self._handle_agent_list,
            "agent.authorize": self._handle_agent_authorize,
            "agent.emergency_stop": self._handle_agent_emergency_stop,
            "tools.list": self._handle_tools_list,
            "workspace.sync_roots": self._handle_workspace_sync_roots,
            "workspace.get_roots": self._handle_workspace_get_roots,
            "voice.devices.list": self._handle_voice_devices_list,
            "voice.input.configure": self._handle_voice_input_configure,
            "voice.output.configure": self._handle_voice_output_configure,
            "voice.recording.start": self._handle_voice_recording_start,
            "voice.recording.stop": self._handle_voice_recording_stop,
            "voice.recording.cancel": self._handle_voice_recording_cancel,
            "voice.transcription.cancel": self._handle_voice_transcription_cancel,
            "voice.speech.speak": self._handle_voice_speech_speak,
            "voice.speech.stop": self._handle_voice_speech_stop,
            "voice.wake_word.configure": self._handle_voice_wake_word_configure,
            "voice.status.get": self._handle_voice_status_get,
            "voice.audio.test": self._handle_voice_audio_test,
        }

        handler = handlers.get(canonical_method)
        if handler is None:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.METHOD_NOT_FOUND,
                    message=f"Unknown method '{request.method}'.",
                    retryable=False,
                ),
            )

        try:
            result = handler(request)
            return ResponseEnvelope(id=request.id, result=result)
        except ValidationError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.INVALID_PARAMS,
                    message=f"Invalid parameters for '{request.method}'.",
                    retryable=False,
                    details={"errors": exc.errors(include_url=False)},
                ),
            )
        except ConversationNotFoundError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.CONVERSATION_NOT_FOUND,
                    message=str(exc),
                    retryable=False,
                ),
            )
        except ConversationBusyError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.CONVERSATION_BUSY,
                    message=str(exc),
                    retryable=True,
                ),
            )
        except TaskNotFoundError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.TASK_NOT_FOUND,
                    message=str(exc),
                    retryable=False,
                ),
            )
        except AgentBusyError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.TASK_BUSY,
                    message=str(exc),
                    retryable=True,
                ),
            )
        except EmergencyStopError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.EMERGENCY_STOP_ACTIVE,
                    message=str(exc),
                    retryable=False,
                ),
            )
        except WorkspaceBoundaryError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.WORKSPACE_BOUNDARY_ERROR,
                    message=str(exc),
                    retryable=False,
                ),
            )
        except WakeWordUnavailableError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.WAKE_WORD_UNAVAILABLE,
                    message=str(exc),
                    retryable=False,
                ),
            )
        except AudioDeviceError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.AUDIO_DEVICE_ERROR,
                    message=str(exc),
                    retryable=True,
                ),
            )
        except SttError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.STT_FAILED,
                    message=str(exc),
                    retryable=True,
                ),
            )
        except TtsError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.TTS_FAILED,
                    message=str(exc),
                    retryable=True,
                ),
            )
        except VoiceTransitionError as exc:
            msg = str(exc)
            code = (
                ErrorCode.EMERGENCY_STOP_ACTIVE
                if "emergency stop" in msg.lower()
                else ErrorCode.RECORDING_ACTIVE
                if "already active" in msg.lower()
                else ErrorCode.MICROPHONE_DISABLED
                if "disabled" in msg.lower()
                else ErrorCode.INVALID_PARAMS
            )
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(code=code, message=msg, retryable=False),
            )
        except EncryptionKeyError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.ENCRYPTION_KEY_ERROR,
                    message=str(exc),
                    retryable=False,
                ),
            )
        except DatabaseUnavailableError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.DATABASE_UNAVAILABLE,
                    message=str(exc),
                    retryable=False,
                ),
            )
        except IpcProtocolError as exc:
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=exc.code,
                    message=exc.message,
                    retryable=exc.retryable,
                    details=exc.details,
                ),
            )
        except Exception as exc:  # noqa: BLE001 - intentional safe boundary
            logger.exception("Unhandled error dispatching %s", request.method, extra={"correlation_id": request.id})
            return ErrorEnvelope(
                id=request.id,
                error=ErrorDetail(
                    code=ErrorCode.INTERNAL_ERROR,
                    message=f"Internal error handling '{request.method}': {type(exc).__name__}",
                    retryable=False,
                ),
            )

    def _require_repo(self) -> NovaRepository:
        if self._db_error is not None:
            code, msg = self._db_error
            if code == ErrorCode.ENCRYPTION_KEY_ERROR:
                raise EncryptionKeyError(msg)
            raise DatabaseUnavailableError(msg)
        if self._repo is None:
            raise DatabaseUnavailableError("Encrypted storage repository is not initialized.")
        return self._repo

    def _require_chat_service(self) -> ChatService:
        self._require_repo()
        assert self._chat_service is not None
        return self._chat_service

    def _require_ledger(self) -> AgentLedgerRepository:
        self._require_repo()
        assert self._ledger is not None
        return self._ledger

    def _require_agent_engine(self) -> AgentEngine:
        self._require_repo()
        assert self._agent_engine is not None
        return self._agent_engine

    def _require_voice_service(self) -> VoiceService:
        self._require_repo()
        assert self._voice_service is not None
        return self._voice_service

    def _check_ollama(self) -> OllamaStatus:
        if self._ollama_checker is not None:
            return self._ollama_checker()
        if self._repo is not None and self._db_error is None:
            try:
                settings = self._repo.get_model_settings()
                return self._provider.health_check(host=settings.host, target_model=settings.model)
            except Exception:  # noqa: BLE001
                pass
        return check_ollama_availability()

    def _handle_handshake(self, request: RequestEnvelope) -> dict[str, Any]:
        params = HandshakeParams.model_validate(request.params)
        if params.supported_versions and PROTOCOL_VERSION not in params.supported_versions:
            major_compatible = any(v.split(".", 1)[0] == "1" for v in params.supported_versions)
            if not major_compatible:
                raise IpcProtocolError(
                    ErrorCode.UNSUPPORTED_PROTOCOL_VERSION,
                    f"Client supported_versions {params.supported_versions} incompatible with {PROTOCOL_VERSION}.",
                    request_id=request.id,
                )

        result = HandshakeResult(
            protocol_version=PROTOCOL_VERSION,
            service_version=__version__,
            python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            pid=os.getpid(),
            capabilities=[
                "ipc-ndjson-v1",
                "ollama-health-check",
                "ollama-streaming-chat",
                "sqlcipher-dpapi-storage",
                "agent-autonomous-execution",
                "voice-local-stt-tts",
            ],
            methods=list(SUPPORTED_METHODS),
        )
        return result.model_dump()

    def _handle_health(self, _request: RequestEnvelope) -> dict[str, Any]:
        ollama = self._check_ollama()
        status = "healthy" if (ollama.reachable and self._db_error is None) else "degraded"
        uptime = max(0.0, round(time.monotonic() - self._start_monotonic, 3))
        result = HealthResult(
            status=status,
            pid=os.getpid(),
            uptime_seconds=uptime,
            ollama=ollama,
        )
        return result.model_dump()

    def _handle_echo(self, request: RequestEnvelope) -> dict[str, Any]:
        params = EchoParams.model_validate(request.params)
        if params.emit_event:
            self.emit(
                "agent.event",
                {"kind": "echo.received", "message": params.message},
                correlation_id=request.id,
            )
        result = EchoResult(
            echo=params.message,
            correlation_id=request.id,
            received_at=datetime.now(timezone.utc).isoformat(),
            pid=os.getpid(),
        )
        return result.model_dump()

    def _handle_shutdown(self, request: RequestEnvelope) -> dict[str, Any]:
        params = ShutdownParams.model_validate(request.params)
        self.shutdown_requested = True
        self.shutdown_services()
        self.emit(
            "service.shutting_down",
            {"reason": params.reason},
            correlation_id=request.id,
        )
        result = ShutdownResult(accepted=True, reason=params.reason)
        return result.model_dump()

    def _handle_conversation_list(self, request: RequestEnvelope) -> dict[str, Any]:
        params = ConversationListParams.model_validate(request.params)
        repo = self._require_repo()
        items = repo.list_conversations(limit=params.limit, search=params.search)
        return {"conversations": [c.model_dump() for c in items]}

    def _handle_conversation_create(self, request: RequestEnvelope) -> dict[str, Any]:
        params = ConversationCreateParams.model_validate(request.params)
        repo = self._require_repo()
        conv = repo.create_conversation(
            title=params.title,
            model=params.model,
            thinking_enabled=params.thinking_enabled,
        )
        return {"conversation": conv.model_dump()}

    def _handle_conversation_get(self, request: RequestEnvelope) -> dict[str, Any]:
        params = ConversationGetParams.model_validate(request.params)
        repo = self._require_repo()
        conv, msgs = repo.get_conversation(params.conversation_id)
        return {
            "conversation": conv.model_dump(),
            "messages": [m.model_dump() for m in msgs],
        }

    def _handle_conversation_rename(self, request: RequestEnvelope) -> dict[str, Any]:
        params = ConversationRenameParams.model_validate(request.params)
        repo = self._require_repo()
        conv = repo.rename_conversation(params.conversation_id, params.title)
        return {"conversation": conv.model_dump()}

    def _handle_conversation_delete(self, request: RequestEnvelope) -> dict[str, Any]:
        params = ConversationDeleteParams.model_validate(request.params)
        repo = self._require_repo()
        deleted = repo.delete_conversation(params.conversation_id)
        if not deleted:
            raise ConversationNotFoundError(f"Conversation '{params.conversation_id}' not found.")
        return {"deleted": True, "conversation_id": params.conversation_id}

    def _handle_conversation_submit(self, request: RequestEnvelope) -> dict[str, Any]:
        params = ConversationSubmitParams.model_validate(request.params)
        chat_svc = self._require_chat_service()
        return chat_svc.submit(
            conversation_id=params.conversation_id,
            content=params.content,
            thinking_enabled=params.thinking_enabled,
            session_id=params.session_id,
            correlation_id=request.id,
        )

    def _handle_conversation_cancel(self, request: RequestEnvelope) -> dict[str, Any]:
        params = ConversationCancelParams.model_validate(request.params)
        chat_svc = self._require_chat_service()
        cancelled, sid = chat_svc.cancel(
            session_id=params.session_id,
            conversation_id=params.conversation_id,
        )
        return {"cancelled": cancelled, "session_id": sid}

    def _handle_settings_get(self, _request: RequestEnvelope) -> dict[str, Any]:
        repo = self._require_repo()
        settings = repo.get_model_settings()
        ollama = self._provider.health_check(host=settings.host, target_model=settings.model)
        return {
            "settings": settings.model_dump(),
            "ollama": ollama.model_dump(),
        }

    def _handle_settings_update(self, request: RequestEnvelope) -> dict[str, Any]:
        params = SettingsUpdateParams.model_validate(request.params)
        repo = self._require_repo()
        updates = params.model_dump(exclude_none=True)
        updated = repo.update_model_settings(updates)
        return {"settings": updated.model_dump()}

    def _handle_models_inspect(self, request: RequestEnvelope) -> dict[str, Any]:
        params = ModelsInspectParams.model_validate(request.params)
        if self._repo is not None and self._db_error is None:
            settings = self._repo.get_model_settings()
            host = settings.host
            model = params.model or settings.model
        else:
            host = os.getenv("NOVA_OLLAMA_BASE_URL", "http://localhost:11434")
            model = params.model or os.getenv("NOVA_OLLAMA_MODEL", "qwen3.5:9b")

        ollama = self._provider.health_check(host=host, target_model=model)
        info = self._provider.inspect_model(host, model) if ollama.reachable else None
        return {
            "ollama": ollama.model_dump(),
            "model_info": info.model_dump() if info else None,
        }

    def _handle_agent_submit(self, request: RequestEnvelope) -> dict[str, Any]:
        params = AgentSubmitParams.model_validate(request.params)
        engine = self._require_agent_engine()
        task = engine.submit_task(
            objective=params.objective,
            conversation_id=params.conversation_id,
            thinking_enabled=params.thinking_enabled,
            budget=params.budget,
            approved_roots=params.approved_roots,
            correlation_id=request.id,
        )
        return {"accepted": True, "task": task.model_dump()}

    def _handle_agent_cancel(self, request: RequestEnvelope) -> dict[str, Any]:
        params = AgentCancelParams.model_validate(request.params)
        engine = self._require_agent_engine()
        cancelled = engine.cancel_task(params.task_id, reason=params.reason)
        return {"cancelled": cancelled, "task_id": params.task_id}

    def _handle_agent_get(self, request: RequestEnvelope) -> dict[str, Any]:
        params = AgentGetParams.model_validate(request.params)
        ledger = self._require_ledger()
        return ledger.get_task_detail(params.task_id)

    def _handle_agent_list(self, request: RequestEnvelope) -> dict[str, Any]:
        params = AgentListParams.model_validate(request.params)
        ledger = self._require_ledger()
        tasks = ledger.list_tasks(limit=params.limit)
        return {
            "tasks": [t.model_dump() for t in tasks],
            "emergency_stop_active": self._agent_engine.emergency_stop_active if self._agent_engine else False,
        }

    def _handle_agent_authorize(self, request: RequestEnvelope) -> dict[str, Any]:
        params = AgentAuthorizeParams.model_validate(request.params)
        engine = self._require_agent_engine()
        resolved = engine.resolve_authorization(
            task_id=params.task_id,
            invocation_id=params.invocation_id,
            decision=params.decision,
            reason=params.reason,
            decided_by=params.decided_by,
        )
        return {"resolved": resolved, "invocation_id": params.invocation_id}

    def _handle_agent_emergency_stop(self, request: RequestEnvelope) -> dict[str, Any]:
        params = AgentEmergencyStopParams.model_validate(request.params)
        engine = self._require_agent_engine()
        cancelled_tasks = engine.set_emergency_stop(params.active, reason=params.reason)
        if self._voice_service is not None:
            self._voice_service.on_emergency_stop(params.active, correlation_id=request.id)
        return {
            "active": engine.emergency_stop_active,
            "cancelled_tasks": cancelled_tasks,
        }

    def _handle_tools_list(self, _request: RequestEnvelope) -> dict[str, Any]:
        engine = self._require_agent_engine()
        return {"tools": [t.model_dump() for t in engine.registry.list_metadata()]}

    def _handle_workspace_sync_roots(self, request: RequestEnvelope) -> dict[str, Any]:
        params = WorkspaceSyncRootsParams.model_validate(request.params)
        engine = self._require_agent_engine()
        synced = engine.sync_approved_roots(params.roots)
        return {"roots": synced}

    def _handle_workspace_get_roots(self, _request: RequestEnvelope) -> dict[str, Any]:
        engine = self._require_agent_engine()
        return {"roots": engine.get_approved_roots()}

    def _handle_voice_devices_list(self, request: RequestEnvelope) -> dict[str, Any]:
        return self._require_voice_service().list_devices(correlation_id=request.id)

    def _handle_voice_input_configure(self, request: RequestEnvelope) -> dict[str, Any]:
        params = VoiceInputConfigureParams.model_validate(request.params)
        return self._require_voice_service().configure_input(
            params.model_dump(exclude_unset=True), correlation_id=request.id
        )

    def _handle_voice_output_configure(self, request: RequestEnvelope) -> dict[str, Any]:
        params = VoiceOutputConfigureParams.model_validate(request.params)
        return self._require_voice_service().configure_output(
            params.model_dump(exclude_unset=True), correlation_id=request.id
        )

    def _handle_voice_recording_start(self, request: RequestEnvelope) -> dict[str, Any]:
        params = VoiceRecordingStartParams.model_validate(request.params)
        return self._require_voice_service().start_recording(
            mode=params.mode,
            route=params.route,
            auto_submit=params.auto_submit,
            conversation_id=params.conversation_id,
            thinking_enabled=params.thinking_enabled,
            correlation_id=request.id,
        )

    def _handle_voice_recording_stop(self, request: RequestEnvelope) -> dict[str, Any]:
        params = VoiceRecordingStopParams.model_validate(request.params)
        return self._require_voice_service().stop_recording(
            recording_id=params.recording_id,
            correlation_id=request.id,
        )

    def _handle_voice_recording_cancel(self, request: RequestEnvelope) -> dict[str, Any]:
        params = VoiceRecordingCancelParams.model_validate(request.params)
        return self._require_voice_service().cancel_recording(
            reason=params.reason,
            correlation_id=request.id,
        )

    def _handle_voice_transcription_cancel(self, request: RequestEnvelope) -> dict[str, Any]:
        params = VoiceTranscriptionCancelParams.model_validate(request.params)
        return self._require_voice_service().cancel_transcription(
            reason=params.reason,
            correlation_id=request.id,
        )

    def _handle_voice_speech_speak(self, request: RequestEnvelope) -> dict[str, Any]:
        params = VoiceSpeechSpeakParams.model_validate(request.params)
        return self._require_voice_service().speak_text(
            text=params.text,
            voice=params.voice,
            speed=params.speed,
            interrupt_existing=params.interrupt_existing,
            correlation_id=request.id,
        )

    def _handle_voice_speech_stop(self, request: RequestEnvelope) -> dict[str, Any]:
        params = VoiceSpeechStopParams.model_validate(request.params)
        return self._require_voice_service().stop_speech(
            reason=params.reason,
            correlation_id=request.id,
        )

    def _handle_voice_wake_word_configure(self, request: RequestEnvelope) -> dict[str, Any]:
        params = VoiceWakeWordConfigureParams.model_validate(request.params)
        return self._require_voice_service().configure_wake_word(
            enabled=params.enabled,
            model_path=params.model_path,
            correlation_id=request.id,
        )

    def _handle_voice_status_get(self, _request: RequestEnvelope) -> dict[str, Any]:
        return self._require_voice_service().get_status()

    def _handle_voice_audio_test(self, request: RequestEnvelope) -> dict[str, Any]:
        params = VoiceAudioTestParams.model_validate(request.params)
        return self._require_voice_service().test_audio(
            action=params.action,
            text=params.text,
            duration_ms=params.duration_ms,
        )
