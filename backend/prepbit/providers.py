"""Authenticated provider adapters. Provider errors expose only stable categories."""
import io
import time
import wave
from urllib.parse import quote
from uuid import uuid4
from xml.etree import ElementTree as XML

import httpx
from pydantic import BaseModel, Field, ValidationError, model_validator

from .settings import Settings


class ProviderError(Exception):
    def __init__(self, code, *, retryable=False, retry_after=0):
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.retry_after = retry_after


class Question(BaseModel):
    question: str = Field(min_length=1)


class Word(BaseModel):
    text: str = Field(min_length=1)
    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_time(self):
        if self.end < self.start:
            raise ValueError("word time")
        return self


class Transcript(BaseModel):
    transcript: str
    words: list[Word] = Field(default_factory=list)

    @classmethod
    def from_speech(cls, data):
        try:
            return cls.model_validate(data)
        except ValidationError:
            # Some recognitions return usable text with absent or malformed word times.
            if isinstance(data, dict) and isinstance(data.get("transcript"), str):
                return cls(transcript=data["transcript"])
            raise ProviderError("invalid_transcript") from None


def wav_duration(blob):
    try:
        with wave.open(io.BytesIO(blob), "rb") as wav:
            frames = wav.getnframes()
            if not frames or len(wav.readframes(frames)) != frames * wav.getnchannels() * wav.getsampwidth():
                raise ValueError
            return frames / wav.getframerate()
    except (wave.Error, EOFError, ZeroDivisionError, ValueError):
        raise ProviderError("invalid_wav") from None


class Providers:
    def __init__(self, settings: Settings, transport=None):
        self.s = settings
        self.transfer_transport = transport
        self.http = httpx.Client(timeout=settings.limits.provider_timeout_seconds, transport=transport,
                                 follow_redirects=False, trust_env=False)
        self.usage = {}

    def close(self):
        self.http.close()

    def request(self, provider, method, path, *, headers=None, **kwargs):
        if self.s.local_only:
            raise ProviderError("provider_disabled_in_local_mode")
        if provider == "azure":
            base = self.s.azure_speech.endpoint
            auth = {"Ocp-Apim-Subscription-Key": self.s.azure_speech.key.get_secret_value()}
        else:
            base = self.s.sarvam.base_url
            auth = {"api-subscription-key": self.s.sarvam.api_key.get_secret_value()}
        try:
            response = self.http.request(method, base + path, headers={**auth, **(headers or {})}, **kwargs)
        except httpx.RequestError:
            raise ProviderError(provider + "_network", retryable=True) from None
        if not response.is_success:
            status = response.status_code
            delay = response.headers.get("Retry-After", "")
            raise ProviderError(f"{provider}_http_{status}", retryable=status == 429 or status >= 500,
                                retry_after=int(delay) if delay.isascii() and delay.isdigit() and len(delay) < 10 else 0)
        return response

    @staticmethod
    def data(response):
        try:
            return response.json()
        except ValueError:
            raise ProviderError("invalid_provider_json") from None

    def voice_catalog(self):
        data = self.data(self.request("azure", "GET", "/cognitiveservices/voices/list"))
        if not isinstance(data, list):
            raise ProviderError("invalid_voice_catalog")
        names = {v.get("ShortName") for v in data if isinstance(v, dict)}
        return {alias: voice.voice_id in names for alias, voice in self.s.azure_speech.voices.items()}

    def speak(self, alias, text):
        voice = self.s.azure_speech.voices[alias]
        ssml = XML.Element("speak", {"version": "1.0", "xmlns": "http://www.w3.org/2001/10/synthesis",
                                     "xml:lang": voice.locale})
        XML.SubElement(ssml, "voice", {"name": voice.voice_id}).text = text
        response = self.request("azure", "POST", "/cognitiveservices/v1",
            headers={"Content-Type": "application/ssml+xml", "X-Microsoft-OutputFormat": self.s.azure_speech.audio_format},
            content=XML.tostring(ssml, encoding="utf-8"))
        wav_duration(response.content)
        return response.content

    def structured_chat(self, name, model, instruction, evidence, *, schema=None):
        schema = schema or model.model_json_schema()
        schema["additionalProperties"] = False
        # Reserve the output budget for the structured response. Question plans
        # only need a short question and source ID for each of up to five turns.
        limit = self.s.limits.chat_output_token_budget
        caps = {"resume_scan": 512, "resume_roast": 1500, "ats_review": 1000, "resume_edits": 2000,
                "interview_plan": 660, "answer_feedback": 720, "feedback_priorities": 256}
        limit = min(limit, caps.get(name, limit))
        response = self.data(self.request("sarvam", "POST", "/v2/chat/completions", json={
            "model": self.s.sarvam.chat_model,
            "reasoning_effort": None, "temperature": 0.2,
            "messages": [{"role":"system","content":instruction},
                         {"role":"user","content":evidence}],
            "response_format":{"type":"json_schema","json_schema":{"name":name,"strict":True,"schema":schema}},
            "max_tokens": limit}))
        try:
            result = model.model_validate_json(response["choices"][0]["message"]["content"])
            self.usage = {k: v for k, v in response.get("usage", {}).items()
                          if k in ("prompt_tokens","completion_tokens","total_tokens") and isinstance(v, int)}
            return result
        except (LookupError, TypeError, AttributeError, ValidationError):
            raise ProviderError("invalid_chat_result") from None

    def question(self, evidence):
        return self.structured_chat("question", Question,
            "Write one short English interview question about the supplied resume evidence.", evidence).question

    def transcribe_short(self, audio):
        duration = wav_duration(audio)
        if duration >= 30 or duration > self.s.limits.max_take_seconds:
            raise ProviderError("short_recording_required")
        response = self.request("sarvam", "POST", "/speech-to-text",
            files={"file": ("answer.wav", audio, "audio/wav")},
            data={"model": self.s.sarvam.speech_model, "language_code": self.s.sarvam.speech_language,
                  "mode": "verbatim", "timestamp_granularity": "word"})
        return Transcript.from_speech(self.data(response))

    def speech_batch(self, method, suffix="", **kwargs):
        return self.data(self.request("sarvam", method, "/speech-to-text/job/v1" + suffix, **kwargs))

    def transfer_speech_file(self, remote, name, audio=None):
        direction = "upload" if audio is not None else "download"
        links = self.speech_batch("POST", "/" + direction + "-files", json={"job_id": remote, "files": [name]})
        try:
            url = httpx.URL(links[direction + "_urls"][name]["file_url"])
            if url.scheme != "https" or not url.host or url.userinfo:
                raise ValueError
        except (KeyError, TypeError, ValueError, httpx.InvalidURL):
            raise ProviderError("invalid_speech_transfer") from None
        headers = {}
        if audio is not None:
            headers["Content-Type"] = "audio/wav"
            if str(links.get("storage_container_type", "")).startswith("Azure"):
                headers["x-ms-blob-type"] = "BlockBlob"
        try:
            with httpx.Client(timeout=self.s.limits.provider_timeout_seconds, transport=self.transfer_transport,
                              trust_env=False, follow_redirects=False) as transfer:
                response = transfer.request("PUT" if audio is not None else "GET", url, headers=headers, content=audio)
        except httpx.RequestError:
            raise ProviderError("speech_transfer_network", retryable=True) from None
        if not response.is_success:
            raise ProviderError("speech_transfer_failed", retryable=response.status_code >= 500 or response.status_code in (403,429))
        if audio is None:
            return Transcript.from_speech(self.data(response))

    def submit_scan(self, document, key):
        if not self.s.sarvam.document_ocr_enabled:
            raise ProviderError("ocr_disabled")
        base = "/doc-ai/v1/job/"
        response = self.data(self.request("sarvam", "POST", base + "parse",
            headers={"Idempotency-Key": key},
            files={"file": ("sample.pdf", document, "application/pdf")},
            data={"language":"en-IN", "output_format":"json"}))
        if not isinstance(response, dict) or not isinstance(response.get("job_id"), str) or not response["job_id"]:
            raise ProviderError("invalid_ocr_job")
        return response["job_id"]

    def scan_result(self, remote_id):
        job = "/doc-ai/v1/job/" + quote(remote_id, safe="") + "/"
        deadline = time.monotonic() + self.s.limits.provider_timeout_seconds
        while time.monotonic() < deadline:
            status = self.data(self.request("sarvam", "GET", job + "status"))
            if not isinstance(status, dict):
                raise ProviderError("invalid_ocr_status")
            state = status.get("status")
            if state == "completed":
                return self.data(self.request("sarvam", "GET", job + "results"))
            if state in ("failed", "rejected", "partially_completed"):
                raise ProviderError("incomplete_ocr")
            time.sleep(1)
        raise ProviderError("ocr_poll_timeout", retryable=True)

    def parse_scan(self, document):
        return self.scan_result(self.submit_scan(document, uuid4().hex))
