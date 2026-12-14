# Prepbit high-level design

Prepbit reads a resume once and indexes its evidence. The same profile supports an AI roast, a reviewed rewrite and an English interview with three to five questions. FastAPI owns the session and its history. The worker uses Sarvam to understand documents and answers, and Azure Speech to speak the interviewer's lines.

## From the prototype to the first working release

The React studio already supports resume upload, review screens, microphone and camera checks, a typed-answer fallback and session history. Today it extracts text in the browser, generates reviews and questions with local rules, and uses voices supplied by the device. The first integrated release runs the existing screens against FastAPI on the development machine, with the backend storing progress and calling the hosted AI services.

| User action | What the integrated application does |
| --- | --- |
| Upload or try the sample | Studio submits the file or pasted text to FastAPI. It shows scan progress and enables practice when the indexed resume is ready. |
| Roast or improve | The review screens display Sarvam findings alongside their source passages. The candidate can accept, edit or skip suggested changes and download the complete revised text. |
| Start an interview | Setup offers Free (three questions) and a ₹49 coming-soon option. The backend enforces the free length. Four- and five-question plans can be exercised in integration tests before payment launches. |
| Choose an interviewer | Setup defaults to **Serena Multilingual** (female). **Phoebe Multilingual** (female) and **Adam Multilingual** (male) remain available. All three use US English. Preview and playback use the same selection across all turns and session refreshes. |
| Return to a session | The browser loads the current turn or report by its workspace-scoped ID. Existing browser-only history remains readable on that device. Sending an old resume to the hosted services requires a new user action. |

## Topology

```mermaid
flowchart LR
  UI["React studio"] -->|"same-origin application API"| API["FastAPI"]
  Config["Private deployment settings"] --> API
  Config --> W["Python worker"]
  API <--> DB[("SQLite and durable jobs")]
  W <--> DB
  API <--> Files[("Private files and audio cache")]
  W <--> Files
  W -->|"masked resume evidence and confirmed answers"| LLM["Sarvam Chat"]
  W -->|"scanned pages when needed"| OCR["Sarvam Document AI"]
  W -->|"candidate answer audio"| ASR["Sarvam Saaras"]
  ASR -->|"verbatim words and timestamps"| W
  W -->|"English interviewer text only"| TTS["Azure Speech"]
  TTS -->|"rendered audio"| W
  API -->|"transcript, feedback and audio playback"| UI
```

The API quickly returns a job ID. The worker claims queued jobs, stores results, and calls external services outside database transactions. Camera self-view stays in the browser. Start with a single-host deployment and one worker. SQLite and asset storage belong to this host. The runtime requires network access for new provider results.

## Provider and technology decisions

| Capability | Owner | Inputs and result |
| --- | --- | --- |
| Ingestion | Python, pypdf, python-docx, TXT decoder | Extract ordered text from native documents and keep stable block IDs. Send image-only pages needing OCR to Sarvam Document AI, preserve their original page references, and offer text correction when OCR is unavailable. [Document AI Parse](https://docs.sarvam.ai/api/api-guides-tutorials/document-intelligence/how-to/parse) |
| Scan, roast and improve | Sarvam Chat Completions V2 | Scan masked blocks into evidence-linked facts. For a roast, cite the weak passage and give a fix. For improvement, use the [ATS review prompt](../prompts/ats-review-v1.md), validate the edits, calculate the score in Python and export the complete approved draft. [Sarvam structured outputs](https://docs.sarvam.ai/api/token-factory/chat-completions) |
| Questions and feedback | Sarvam Chat through the same account and adapter | Generate 3–5 English questions tied to evidence. Review every confirmed question and answer, return exact supporting quotes and concrete practice suggestions. An early finish yields partial coverage. |
| Interviewer speech | Azure AI Speech multilingual neural text-to-speech | The backend resolves the chosen alias using the private voice catalog and sends Azure the English script for synthesis. Cache each rendered question for replay. Verify both configured voices against the deployment region before enabling playback. [Azure voice catalog](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support) |
| Candidate speech | Sarvam Saaras in English verbatim mode | Capture each answer separately. Request word timestamps and derive observed fillers and within-answer gaps in the worker. The transcript is editable. Typed answers receive content feedback only. [Sarvam word timestamps](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/how-to/word-level-timestamps) |
| Service and persistence | Python 3.11+, FastAPI, Uvicorn, Pydantic, SQLite WAL and private files | One workspace cookie scopes resources. Leased jobs handle asynchronous work and short transactions protect session state. [SQLite WAL](https://sqlite.org/wal.html) |

## Interview flow

1. The candidate uploads a resume and confirms any uncertain extraction. The scan records skills, roles, actions and outcomes with exact source quotes. All later work references the same resume version.
2. The candidate selects Free and previews an English voice. Sarvam generates the full plan for the authorized length. Questions cover ownership, decisions, outcomes and, where supported, testing or impact.
3. Azure renders the question text. The candidate hears the selected voice or reads the question. Replay uses the existing audio asset. Start microphone capture after playback so the interviewer's speech stays outside the candidate's recording.
4. During recording, supported browsers show a live draft in the answer box using their speech service. Local practice keeps this text for review. In hosted mode, the worker sends the finished recording to Sarvam and returns an editable transcript. Derive within-answer gap estimates from consecutive word timestamps and keep uncertain fillers visible as candidates. Candidates may type an answer directly.
5. Freeze the confirmed answers on final submission. Generate feedback on content using the resume, questions and confirmed answers. Attach measured delivery observations separately, with coverage and the recording timestamps that support them.

## Account configuration and data boundaries

API, worker and maintenance commands read the same private configuration file. Its [configuration contract](../config/README.md) covers both accounts, database and asset paths, server origins, voice aliases, limits and the restart procedure. The [template](../config/settings.example.toml) is the central catalog for suggested operational values. The frontend calls relative application routes and retrieves public voice options from the API.

Explain provider processing before upload or recording. Native resume parsing is local. Scan, roast and interview reasoning send only the evidence needed for the task, with contact details masked. OCR sends page images which may contain visible contact details; allow pasted text as an alternative. Candidate recordings go to Sarvam. Azure receives the question or preview script, which may reference a project. The webcam preview never leaves the browser. Application-side deletion covers the local database and files. Provider retention is governed by the applicable service settings and terms.

## Cost, capacity and failure handling

- Sarvam's pay-as-you-go account uses one credit balance across its APIs. Verified accounts have a signup grant and billable usage includes chat tokens, submitted audio and any OCR pages. Azure's F0 Speech tier currently includes 500,000 neural TTS characters per month, subject to resource and rate limits. A paid Azure resource incurs its own usage charges. Track both accounts and keep billable smoke tests explicit. [Sarvam pricing](https://docs.sarvam.ai/api/getting-started/pricing) · [Azure Speech pricing](https://azure.microsoft.com/en-in/pricing/details/speech/)
- For a zero-spend prototype, use Azure F0 and the available Sarvam signup credits with auto-recharge disabled. When an allowance runs out, pause the affected capability. Enable paid usage only by an explicit account decision. [Sarvam billing controls](https://docs.sarvam.ai/api/platform/billing)
- Prioritize submitted answers over pre-rendering later questions. Cache rendered questions and avoid resending an entire resume for unrelated tasks. Start at three questions. The free and future ₹49 tiers can set different lengths within the supported range. Checkout is a later milestone.
- On Azure failure, show the written question and use any available cached audio. On transcription failure, preserve a retryable take and offer typing. OCR failure leads to the paste/correction flow. If reasoning is unavailable, keep saved work and expose a retryable status. Monitor throttling, exhausted balances, timeouts and authentication failures separately.
- Keep source uploads until successful extraction and raw answer audio until successful analysis. Default retry inputs to a 24-hour window and derived history to 30 days. Deletion and late-arriving job results follow the [LLD](LLD.md).

## Release demonstration

From a fresh browser workspace, upload a resume, verify a cited roast, accept one rewrite and download it. Complete a three-question English interview with the selected voice, correct a transcript and reopen the saved feedback after refresh. Repeat the voice check with the other interviewer. The report must cover every confirmed answer, link observations to the relevant words and mark typed turns as unmeasured for speech. Finally, delete the workspace's resume and confirm its recordings and dependent reports are inaccessible. The [sprint plan](../planning/sprints.md) assigns each part of this demonstration to an implementation milestone.
