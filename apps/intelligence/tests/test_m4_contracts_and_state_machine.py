"""Tests for M4 voice IPC contracts, SQLCipher v3 preferences migration, and voice state machine."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from nova.ipc.protocol import (
    VoiceInputConfigureParams,
    VoiceOutputConfigureParams,
    VoicePreferences,
    VoiceRecordingStartParams,
    VoiceSpeechSpeakParams,
)
from nova.storage.database import EncryptedDatabase
from nova.storage.repository import NovaRepository
from nova.voice.state_machine import VoiceStateMachine, VoiceTransitionError


def test_m4_schema_and_strict_contract_validation() -> None:
    schema_path = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "json-schema" / "m4-voice.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert schema["$id"] == "https://nova.local/schemas/ipc-m4-voice-v1.1.json"
    assert "VoiceState" in schema["$defs"]
    assert "VoicePreferences" in schema["$defs"]

    p = VoicePreferences()
    assert p.microphone_enabled is False
    assert p.wake_word_enabled is False
    assert p.stt_model == "small.en"
    assert p.tts_voice == "af_heart"

    with pytest.raises(ValidationError):
        VoiceSpeechSpeakParams(text="   ")
    with pytest.raises(ValidationError):
        VoiceOutputConfigureParams(tts_speed=5.0)
    with pytest.raises(ValidationError):
        VoiceInputConfigureParams(stt_model="gpt-4o-transcribe")  # type: ignore[arg-type]
    start = VoiceRecordingStartParams(mode="push_to_talk", route="agent")
    assert start.auto_submit is True


def test_sqlcipher_v3_voice_preferences_persistence(tmp_path: Path) -> None:
    db = EncryptedDatabase(db_path=tmp_path / "nova.db", key_hex_override="11223344" * 8)
    db.open()
    repo = NovaRepository(db)

    initial = repo.get_voice_preferences()
    assert initial.microphone_enabled is False
    assert initial.wake_word_enabled is False
    assert initial.stt_model == "small.en"

    updated = repo.update_voice_preferences(
        {
            "microphone_enabled": True,
            "stt_model": "base.en",
            "tts_voice": "af_bella",
            "tts_speed": 1.15,
            "input_device_id": "wasapi:9",
            "input_device_name": "Microphone Array",
        }
    )
    assert updated.microphone_enabled is True
    assert updated.stt_model == "base.en"
    assert updated.tts_voice == "af_bella"
    assert updated.tts_speed == 1.15
    assert repo.get_voice_preferences().input_device_id == "wasapi:9"
    db.close()


def test_voice_state_machine_guards_and_epochs() -> None:
    sm = VoiceStateMachine()
    snap = sm.snapshot()
    assert snap.state == "idle"
    assert snap.microphone_status == "off"

    # Cannot record before explicit microphone opt-in
    with pytest.raises(VoiceTransitionError, match="disabled"):
        sm.begin_recording("rec_1")

    sm.set_policy_flags(microphone_enabled=True)
    rec = sm.begin_recording("rec_1")
    assert rec.state == "recording"
    assert rec.microphone_status == "recording"
    rec_epoch = rec.epoch

    # Concurrent recording blocked
    with pytest.raises(VoiceTransitionError, match="already active"):
        sm.begin_recording("rec_2")

    # Stale epoch refused
    with pytest.raises(VoiceTransitionError, match="Stale"):
        sm.begin_transcribing("rec_1", rec_epoch - 1)

    tr = sm.begin_transcribing("rec_1", rec_epoch)
    assert tr.state == "transcribing"
    assert tr.microphone_status == "processing"

    th = sm.begin_thinking(epoch=rec_epoch, task_id="task_1")
    assert th.state == "thinking"

    # Cancellation advances epoch and blocks stale or unsettled speech
    sm.cancel()
    with pytest.raises(VoiceTransitionError, match="stale"):
        sm.begin_speaking("sp_stale", expected_epoch=rec_epoch)
    with pytest.raises(VoiceTransitionError, match="cancelled"):
        sm.begin_speaking("sp_unsettled")

    sm.settle()
    sp = sm.begin_speaking("sp_1")
    assert sp.state == "speaking"
    assert sp.microphone_status == "speaking"

    # Emergency stop cancels active playback and blocks subsequent recording
    stopped = sm.set_policy_flags(emergency_stop=True)
    assert stopped.microphone_status == "off"
    with pytest.raises(VoiceTransitionError, match="Emergency stop"):
        sm.begin_recording("rec_3")
