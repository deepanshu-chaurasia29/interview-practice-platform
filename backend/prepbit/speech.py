"""Recorded answer validation, resumable English transcription and uncalibrated observations."""
import io
import re
import wave
from urllib.parse import quote

from .providers import ProviderError, Transcript
from .scan import Checkpoints

MAX_WAV = 32 * 1024 * 1024


class BatchPending(Exception):
    """The provider accepted the job and polling should resume later."""


def inspect_wav(data, max_seconds):
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            rate, frames = wav.getframerate(), wav.getnframes()
            if (wav.getnchannels() != 1 or wav.getsampwidth() != 2 or wav.getcomptype() != "NONE"
                    or not 8000 <= rate <= 48000 or not frames):
                raise ValueError
            duration = frames / rate
            if duration > max_seconds:
                raise ProviderError("recording_too_long")
            pcm = wav.readframes(frames)
            if len(pcm) != frames * 2:
                raise ValueError
            return duration, not pcm.strip(b"\0")
    except (wave.Error, EOFError, ValueError, RuntimeError, OverflowError):
        raise ProviderError("invalid_recording") from None


def tokens(text):
    return re.findall(r"[a-z0-9]+", text.casefold())


def analyze(transcript, duration, reason=None):
    text = transcript.transcript.strip()
    result = {"transcript": text, "duration": duration, "words": [], "events": [],
              "timing": "unmeasured", "reason": reason, "score": None}
    if reason:
        return result
    if not text or not tokens(text):
        result["reason"] = "no_speech"
        return result
    words = transcript.words
    normalized = [tokens(w.text) for w in words]
    if (not words or any(not t for t in normalized) or
            [t for group in normalized for t in group] != tokens(text) or
            any(w.end <= w.start or w.end > duration or (i and w.start < words[i-1].end)
                for i, w in enumerate(words))):
        result["reason"] = "unreliable_word_times"
        return result

    result.update(words=[w.model_dump() for w in words], timing="candidates")
    labels = [" ".join(t) for t in normalized]
    events = result["events"]

    def event(kind, start, end, label):
        events.append({"kind":kind, "start":round(start, 3), "end":round(end, 3), "text":label})

    for i, word in enumerate(words):
        if i and round(word.start - words[i-1].end, 6) >= .7:
            event("gap", words[i-1].end, word.start, f"{words[i-1].text} … {word.text}")
        label = labels[i]
        if re.fullmatch(r"(?:um+|uh+)", label):
            event("filler", word.start, word.end, word.text)
        elif labels[i:i+2] in (["you", "know"], ["i", "mean"]):
            if labels[i:i+3] != ["i", "mean", "to"]:
                event("phrase", word.start, words[i+1].end, word.text + " " + words[i+1].text)
        elif label == "like" and (i == 0 or labels[i-1] not in
                {"i", "we", "they", "would", "really", "look", "looks", "looked", "feel", "felt",
                 "things", "tools", "such", "something", "more", "just"}) and labels[i+1:i+2] != ["to"]:
            event("phrase", word.start, word.end, word.text)
    return result


def transcribe_batch(client, progress, data):
    remote = progress.step("speech-remote")
    if not remote:
        if progress.step("speech-creating"):
            raise ProviderError("speech_submission_uncertain")
        progress.step("speech-creating", True)
        params = {"model":client.s.sarvam.speech_model, "language_code":client.s.sarvam.speech_language,
                  "mode":"verbatim", "timestamp_granularity":"word"}
        try:
            created = client.speech_batch("POST", json={"job_parameters":params})
        except ProviderError as exc:
            if exc.code == "sarvam_http_429":
                progress.step("speech-creating", False)
            raise
        remote = created.get("job_id") if isinstance(created, dict) else None
        if not isinstance(remote, str) or not remote:
            raise ProviderError("invalid_speech_job")
        progress.step("speech-remote", remote)
    path = "/" + quote(remote, safe="")
    if not progress.step("speech-uploaded"):
        client.transfer_speech_file(remote, "answer.wav", data)
        progress.step("speech-uploaded", True)
    if not progress.step("speech-starting"):
        progress.step("speech-starting", True)
        client.speech_batch("POST", path + "/start")
        progress.step("speech-started", True)
        raise BatchPending()
    status = client.speech_batch("GET", path + "/status")
    state = status.get("job_state") if isinstance(status, dict) else None
    if state in ("Accepted", "Pending", "Running"):
        if state == "Accepted" and not progress.step("speech-started"):
            client.speech_batch("POST", path + "/start")
            progress.step("speech-started", True)
        raise BatchPending()
    if state != "Completed":
        raise ProviderError("speech_batch_failed")
    try:
        name = status["job_details"][0]["outputs"][0]["file_name"]
        if not isinstance(name, str) or not name:
            raise ValueError
    except (LookupError, TypeError, ValueError):
        raise ProviderError("invalid_speech_batch_result") from None
    return client.transfer_speech_file(remote, name)


def transcribe_take(store, job, factory):
    with store.transaction() as db:
        row = db.execute("""SELECT a.wav,a.duration,r.mode FROM takes a JOIN interview_turns t ON t.id=a.question_id
            JOIN interviews i ON i.id=t.interview_id JOIN resumes r ON r.id=i.resume_id WHERE a.id=?""",
            (job.id,)).fetchone()
    data, duration = row["wav"], row["duration"]
    if row["mode"] == "local":
        return analyze(Transcript(transcript=""), duration, "local_manual")
    if store.settings.local_only or job.account != store.settings.sarvam.account_ref:
        raise ProviderError("account_changed")
    _, silent = inspect_wav(data, store.settings.limits.max_take_seconds)
    if silent:
        return analyze(Transcript(transcript=""), duration, "no_speech")
    client = factory(store.settings)
    try:
        progress = Checkpoints(store, job)
        if duration < 30:
            if progress.step("speech-sent"):
                raise ProviderError("speech_submission_uncertain")
            progress.step("speech-sent", True)
            try:
                transcript = client.transcribe_short(data)
            except ProviderError as exc:
                if exc.code == "sarvam_http_429":
                    progress.step("speech-sent", False)
                raise
        else:
            transcript = transcribe_batch(client, progress, data)
        return analyze(transcript, duration)
    finally:
        client.close()
