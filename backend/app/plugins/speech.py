from __future__ import annotations

import base64
import importlib.util
import io
import logging
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import wave
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway
from app.plugins.local_models import (
    decode_upload,
    piper_model_path,
    upload_suffix,
    whisper_download_allowed,
    whisper_download_root,
    whisper_model,
)
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class SpeechApprovalRequired(Exception):
    pass


class SpeechUnavailableError(Exception):
    pass


class SpeechPlugin:
    manifest = PluginManifest(
        plugin_id="speech",
        display_name="Local Speech & Voice Bridge",
        description="Yerel Piper / Windows SAPI TTS, faster-whisper konuşma tanıma ve onaylı sesli komut önizleme köprüsü.",
        actions=("status", "synthesize", "transcribe", "synthesize_system_tts", "voice_command_preview"),
    )

    audio_suffixes: ClassVar[frozenset[str]] = frozenset({".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm", ".mp4", ".mov", ".mkv"})
    max_text_chars: ClassVar[int] = 5_000
    max_audio_bytes: ClassVar[int] = 100_000_000
    max_transcript_chars: ClassVar[int] = 200_000

    def __init__(self, gateway: PluginGateway) -> None:
        self.gateway = gateway
        self._voice: Any = None
        self._voice_path: Path | None = None
        self._whisper: Any = None
        self._lock = threading.Lock()

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return self.status()
        if action == "synthesize":
            return await self._synthesize(payload)
        if action == "transcribe":
            return await self._transcribe(payload)
        if action == "synthesize_system_tts":
            return await self._synthesize_system_tts(payload)
        if action == "voice_command_preview":
            return await self._voice_command_preview(payload)
        raise ValueError(f"Unsupported speech action: {action}")

    def status(self) -> dict[str, Any]:
        voice = piper_model_path()
        piper_installed = importlib.util.find_spec("piper") is not None
        whisper_installed = importlib.util.find_spec("faster_whisper") is not None
        windows_sapi = os.name == "nt" and shutil.which("powershell") is not None
        return {
            "tts": {
                "available": (piper_installed and voice.is_file()) or windows_sapi,
                "piper_installed": piper_installed,
                "voice_path": str(voice),
                "voice_present": voice.is_file(),
                "windows_sapi_available": windows_sapi,
            },
            "stt": {
                "available": whisper_installed,
                "faster_whisper_installed": whisper_installed,
                "model": whisper_model(),
                "download_allowed": whisper_download_allowed(),
                "ffmpeg": shutil.which("ffmpeg") is not None,
            },
            "voice_command_bridge": True,
        }

    async def _synthesize(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise SpeechApprovalRequired("Saving synthesized speech requires approved=true.")
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > self.max_text_chars:
            raise ValueError(f"text must be a non-empty string up to {self.max_text_chars} characters.")
        audio = await run_thread(partial(self._render_wav, text.strip()), logger)
        return await self.gateway.invoke(
            "assets",
            "store",
            {
                "approved": True,
                "kind": "audio",
                "filename": "konusma.wav",
                "media_type": "audio/wav",
                "source": "speech",
                "metadata": {"text_length": len(text), "voice": piper_model_path().stem},
                "content_base64": base64.b64encode(audio).decode("ascii"),
            },
        )

    def _render_wav(self, text: str) -> bytes:
        voice_path = piper_model_path()
        if not voice_path.is_file():
            raise SpeechUnavailableError(f"Piper voice model was not found: {voice_path}")
        try:
            from piper import PiperVoice
        except ImportError as exc:
            raise SpeechUnavailableError("piper-tts is not installed.") from exc
        with self._lock:
            if self._voice is None or self._voice_path != voice_path:
                self._voice = PiperVoice.load(str(voice_path))
                self._voice_path = voice_path
            with tempfile.TemporaryDirectory(prefix="deeppanda-tts-") as directory:
                output = Path(directory) / "speech.wav"
                with wave.open(str(output), "wb") as wav_file:
                    self._voice.synthesize_wav(text, wav_file)
                return output.read_bytes()

    async def _transcribe(self, payload: dict[str, Any]) -> dict[str, Any]:
        suffix = upload_suffix(payload, self.audio_suffixes)
        raw = decode_upload(payload, self.max_audio_bytes)
        language = payload.get("language")
        if language is not None and (not isinstance(language, str) or not language.isalpha() or len(language) > 5):
            raise ValueError("language must be a short ISO language code such as 'tr'.")
        return await run_thread(partial(self.transcribe_bytes, raw, suffix, language), logger)

    def transcribe_bytes(self, raw: bytes, suffix: str, language: str | None = None) -> dict[str, Any]:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise SpeechUnavailableError("faster-whisper is not installed.") from exc
        with tempfile.TemporaryDirectory(prefix="deeppanda-stt-") as directory:
            source = Path(directory) / f"input{suffix}"
            source.write_bytes(raw)
            audio = source
            if suffix != ".wav":
                ffmpeg = shutil.which("ffmpeg")
                if ffmpeg is None:
                    raise SpeechUnavailableError("FFmpeg is required to decode non-WAV audio.")
                audio = Path(directory) / "audio.wav"
                try:
                    subprocess.run(
                        [ffmpeg, "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", str(audio)],
                        check=True, capture_output=True, timeout=600, shell=False,
                    )
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                    raise ValueError("Audio could not be decoded by FFmpeg.") from exc
            with self._lock:
                if self._whisper is None:
                    self._whisper = WhisperModel(
                        whisper_model(),
                        device="cpu",
                        compute_type="int8",
                        download_root=str(whisper_download_root()),
                        local_files_only=not whisper_download_allowed(),
                    )
                segments, info = self._whisper.transcribe(str(audio), language=language or None)
                parts = []
                total = 0
                for segment in segments:
                    item = {"start": round(segment.start, 2), "end": round(segment.end, 2), "text": segment.text.strip()}
                    total += len(item["text"]) + 1
                    if total > self.max_transcript_chars:
                        break
                    parts.append(item)
        return {
            "language": getattr(info, "language", language or ""),
            "duration_seconds": round(float(getattr(info, "duration", 0.0)), 2),
            "transcript": " ".join(item["text"] for item in parts),
            "segments": parts,
            "truncated": total > self.max_transcript_chars,
        }

    async def _synthesize_system_tts(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise SpeechApprovalRequired("Synthesizing and storing TTS audio requires approved=true.")
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > self.max_text_chars:
            raise ValueError(f"text must be a non-empty string up to {self.max_text_chars} characters.")
        rate = max(-5, min(5, int(payload.get("rate", 0))))
        audio_bytes, engine_used = await run_thread(
            partial(self._render_offline_system_wav, text.strip(), rate), logger
        )
        stored = await self.gateway.invoke(
            "assets",
            "store",
            {
                "approved": True,
                "kind": "audio",
                "filename": "deeppanda_sesli_yanit.wav",
                "media_type": "audio/wav",
                "source": "speech",
                "metadata": {"text_length": len(text.strip()), "engine": engine_used, "rate": rate},
                "content_base64": base64.b64encode(audio_bytes).decode("ascii"),
            },
        )
        return {**stored, "engine": engine_used, "wav_bytes": len(audio_bytes)}

    def _render_offline_system_wav(self, text: str, rate: int = 0) -> tuple[bytes, str]:
        # 1) Try Piper first if installed and voice file is present
        voice_path = piper_model_path()
        if importlib.util.find_spec("piper") is not None and voice_path.is_file():
            return self._render_wav(text), "piper_neural"

        # 2) On Windows, use built-in offline System.Speech.Synthesis (passing text via stdin, zero injection risk)
        pwsh = shutil.which("powershell")
        if os.name == "nt" and pwsh is not None:
            with tempfile.TemporaryDirectory(prefix="deeppanda-sapi-") as directory:
                out_wav = Path(directory) / "sapi_out.wav"
                ps_script = (
                    "$ErrorActionPreference='Stop';"
                    "Add-Type -AssemblyName System.Speech;"
                    "$text=[Console]::In.ReadToEnd();"
                    "$synth=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                    f"$synth.Rate={int(rate)};"
                    "$synth.SetOutputToWaveFile($args[0]);"
                    "$synth.Speak($text);"
                    "$synth.Dispose()"
                )
                proc = subprocess.run(
                    [pwsh, "-NoProfile", "-NonInteractive", "-Command", ps_script, str(out_wav)],
                    input=text,
                    text=True,
                    encoding="utf-8",
                    capture_output=True,
                    timeout=30,
                    check=False,
                    shell=False,
                )
                if proc.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 44:
                    return out_wav.read_bytes(), "windows_sapi"

        # 3) Headless CI / non-Windows fallback: deterministic valid 16-bit PCM RIFF/WAVE cadence cue
        sample_rate = 16_000
        words = max(1, min(len(text.split()), 24))
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            frames = bytearray()
            for w_idx in range(words):
                freq = 440.0 + (w_idx % 5) * 55.0
                tone_samples = int(sample_rate * 0.06)
                gap_samples = int(sample_rate * 0.02)
                for s in range(tone_samples):
                    amp = int(7000 * math.sin(2.0 * math.pi * freq * (s / sample_rate)))
                    frames.extend(struct.pack("<h", amp))
                frames.extend(b"\x00\x00" * gap_samples)
            wf.writeframes(bytes(frames))
        return buf.getvalue(), "synthetic_pcm_fallback"

    async def _voice_command_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
        utterance = str(payload.get("transcript") or payload.get("command_text") or "").strip()
        if not utterance and payload.get("content_base64"):
            stt = await self._transcribe(payload)
            utterance = str(stt.get("transcript") or "").strip()
        if not utterance:
            raise ValueError("Sesli komut önizlemesi için 'command_text' veya ses kaydı ('content_base64') gereklidir.")

        low = utterance.lower()
        plugin = "system"
        action = "hardware"
        suggested_payload: dict[str, Any] = {}
        requires_approval = False
        rationale = "Donanım ve sistem özeti sorgusu algılandı."

        if any(k in low for k in ("scada", "plc", "modbus", "4-20", "telemetri", "sensör", "sensor")):
            plugin = "scada_studio"
            if any(k in low for k in ("rapor", "devreye alma", "belge")):
                action = "generate_engineering_report"
                suggested_payload = {"board_id": "stm32_rs485_rtu", "preset": "pump_pressure_station"}
                rationale = "Endüstriyel SCADA saha devreye alma raporu komutu algılandı."
            else:
                action = "simulate_live_telemetry"
                suggested_payload = {"board_id": "stm32_rs485_rtu", "preset": "pump_pressure_station", "ticks": 16}
                rationale = "Canlı SCADA NAMUR NE43 telemetri simülasyonu komutu algılandı."
        elif any(k in low for k in ("veritabanı", "veritabani", "sqlite", "tablo")):
            plugin, action = "database", "overview"
            rationale = "Salt-okunur SQLite veritabanı envanter komutu algılandı."
        elif any(k in low for k in ("hata tara", "tanılama", "tanilama", "lint", "analiz et")):
            plugin, action = "diagnostics", "scan"
            rationale = "Çalışma alanı statik hata taraması komutu algılandı."
        elif any(k in low for k in ("proje üret", "proje yaz", "otonom mühendis", "program yaz", "uygulama yap")):
            plugin, action = "deeppanda_native_brain", "engineer_project"
            clean_goal = re.sub(r"\s+", " ", utterance)[:200]
            suggested_payload = {"goal": clean_goal, "template": "auto", "max_heal_rounds": 3, "approved": True}
            requires_approval = True
            rationale = "Sovereign v1.8 Öz-İyileşen Otonom Mühendis proje üretim komutu algılandı (onay gerektirir)."
        elif any(k in low for k in ("güncelle", "guncelle", "sürüm kontrol", "kurulum sihirbaz")):
            plugin, action = "updater", "onboarding_status"
            rationale = "Kurulum hazırlığı ve sürüm durumu kontrol komutu algılandı."

        return {
            "utterance": utterance,
            "matched_plugin": plugin,
            "matched_action": action,
            "suggested_payload": suggested_payload,
            "requires_approval": requires_approval,
            "executed": False,
            "rationale": rationale,
        }
