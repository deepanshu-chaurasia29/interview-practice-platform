"""Operator-initiated synthetic provider checks and preview generation."""
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

from .providers import ProviderError, Providers, wav_duration

PREVIEW_TEXT = "Tell me how you tested the API for your project."
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/sample-scan.pdf"


def preview_path(settings, alias):
    az = settings.azure_speech
    voice = az.voices[alias]
    identity = [az.account_ref, az.endpoint, voice.voice_id, voice.locale, az.audio_format, PREVIEW_TEXT]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    return settings.storage.assets_dir / "previews" / (key + ".wav")


def save_preview(path, audio):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        tmp = Path(file.name)
    try:
        tmp.write_bytes(audio)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def run_smoke(settings, *, provider_factory=Providers, report=print):
    client = provider_factory(settings)

    def timed(name, action):
        start = time.monotonic()
        value = action()
        report(f"{name} OK ({time.monotonic() - start:.2f}s)")
        return value

    try:
        catalog = timed("Azure regional voice list", client.voice_catalog)
        missing = [alias for alias, available in catalog.items() if not available]
        if missing:
            raise ProviderError("azure_voices_unavailable: " + ", ".join(missing))
        sample = None
        for alias in catalog:
            audio = timed("Azure " + alias, lambda: client.speak(alias, PREVIEW_TEXT))
            save_preview(preview_path(settings, alias), audio)
            report(f"{alias}: {len(PREVIEW_TEXT)} submitted characters")
            if alias == settings.azure_speech.default_voice:
                sample = audio
        question = timed("Sarvam structured chat", lambda: client.question("Built and tested a calendar API."))
        if not question.strip():
            raise ProviderError("empty_question")
        report("Chat usage: " + json.dumps(client.usage))
        transcript = timed("Sarvam timestamped speech", lambda: client.transcribe_short(sample))
        if not transcript.words or not transcript.transcript.strip():
            raise ProviderError("missing_timed_words")
        report(f"{len(transcript.words)} timed words, {wav_duration(sample):.2f}s submitted")
        if settings.sarvam.document_ocr_enabled:
            result = timed("Sarvam scanned page", lambda: client.parse_scan(FIXTURE.read_bytes()))
            if "resume" not in json.dumps(result).lower():
                raise ProviderError("ocr_fixture_text_missing")
            report("OCR: one submitted page")
        else:
            report("OCR skipped by settings")
    finally:
        client.close()
