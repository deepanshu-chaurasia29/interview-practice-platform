# Low-level design

The browser uses the same-origin `/api/v1` contract. In development the launcher supplies the Vite server's proxy target from the private settings. A single-host launch serves the built frontend and API under one origin. Provider access happens in the worker.

## Components and ownership

| Proposed Python module | Responsibility |
| --- | --- |
| `settings` | Parse the [central settings contract](../config/README.md) once at process startup. Pass validated, read-only settings to API, worker, storage and client factories. |
| `api` | Authenticate workspace requests, validate input, return job IDs and serve authorized assets. Project public voice aliases, labels and supported limits from settings. |
| `ingest` | Extract PDF/DOCX/TXT blocks locally, submit deficient pages to Sarvam Document AI when enabled and map their OCR results back to source pages. |
| `providers.sarvam` | One configured Sarvam client for structured chat, document parsing and timestamped speech. Translate application inputs into provider requests and normalize error categories. |
| `providers.azure_speech` | Initialize Azure Speech from the configured region and key. Resolve the selected alias to locale and provider voice ID and return audio in the configured format. |
| `reviews` and `interviews` | Validate evidence, calculate rubric scores, apply accepted edits, own the question plan and turn state, and publish the final report. |
| `speech` | Normalize answer audio, interpret word timing and observed fillers, and cache Azure renders. |
| `store` and `worker` | Own SQLite transactions, file retention, durable provider job handles, bounded retries and publication of results. |

Provider base URLs, resource regions, model IDs, voice IDs, keys, storage locations and listen ports are injected settings. Protocol routes and JSON field names are stable adapter contracts. Keep each provider's credential on its own client. Use a separate client for signed upload/download URLs issued by a provider, omit subscription credentials on those transfers and keep signed URLs out of logs.

## Stored records

Use UUIDs, UTC timestamps and SQLite foreign keys. Scope reads, job lookups, streams, cached audio and deletes to the owning browser workspace. Use a random opaque HttpOnly, SameSite=Strict cookie with a hashed server-side token. Validate the Host and Origin of write requests against the settings for this deployment. The first release serves one OS user on loopback and makes authenticated outbound requests to the configured providers.

| Record | Key fields and constraints |
| --- | --- |
| Workspace | `id, token_hash, created_at, expires_at` |
| ResumeVersion | `id, workspace_id, parent_id?, filename, source_kind, input_digest, state, parser_version, observations_json, profile_json`. Original blocks are immutable. A correction or accepted draft creates a child version. |
| Block | `resume_version_id, block_id, ordinal, section, page_or_paragraph, text, editable`. Unique block ID and ordinal within each version. Keep contact blocks in exports and mask them in LLM requests. |
| Review | `id, resume_version_id, kind, spice_or_jd_digest, prompt_version, model_ref, result_json, decisions_json, revision`. Keep the before text, accepted/skipped/manual decisions and accepted version ID. |
| Interview and Question | `id, resume_version_id, target_role, voice_alias, count, state, current_ordinal, revision`. Each question has `id, interview_id, ordinal, intent, text, evidence_ids, quote`. Unique interview/ordinal. Freeze plan after validation. |
| Take | `id, question_id, state, audio_digest, source_rate, sample_count, transcript_raw, timed_words, timing_coverage, events, metrics, analyzer_version`. A retry can reuse a take. A re-record creates a new take. |
| Answer | `id, question_id UNIQUE, take_id?, input_mode, confirmed_text, confirmed_at`. User corrections affect confirmed text. Audio evidence stays tied to its take. |
| Report | `interview_id UNIQUE, answer_snapshot_digest, rubric_version, model_ref, report_json`. Store reviewed turn IDs and delivery coverage. |
| Job and Asset | Job stores kind, owner, input version/digest, state, attempts, lease token/expiry, result ID and error code. Asset stores owner, relative generated path, type, size, digest and expiry. A provider operation stores provider, account label, local job ID, input digest, submission state and remote job ID when available. Use this record to resume polling across restarts. Idempotency records map owner, route and key to payload digest and outcome. Model references contain provider, model ID and reported revision when available. |

Write artifacts to a private staging file and rename atomically on the same volume. Publish the asset ID only after its file is complete. Clear abandoned staging files on restart. Ownership checks precede serving any file.

## HTTP contract

Paths below follow `/api/v1`. Long tasks return HTTP 202 with `{job_id, resource_id, state}`. Poll `GET /jobs/{id}` for `queued | running | succeeded | failed`, stage, result URL or a structured error. For example, a scan can return `{"job_id":"j1","resource_id":"r1","state":"queued"}`. Example IDs in this document are shortened for readability.

| Method and path | Request and result |
| --- | --- |
| POST /workspaces | Create or resume the local cookie-backed workspace. Return capabilities and expiry. |
| POST /resumes | Multipart PDF, DOCX or TXT up to 5 MiB, or JSON with pasted text and filename. Create an immutable version and scan job. |
| GET /resumes/{id} | Return extraction state, ordered blocks, parser observations and validated profile. If state is needs_text, include the affected pages and guidance. |
| POST /resumes/{id}/corrections | Submit corrected text. Create a child version, rerun scan, keep older reports attached to their original version. |
| POST /resumes/{id}/reviews | Roast takes kind and spice. Improve takes kind, mode (review or score_only), optional job description and target role. Return review ID and job ID. |
| GET /reviews/{id} | Return quoted findings or criteria, accepted draft, score details and proposed patches. |
| PATCH /reviews/{id}/decisions | Send expected_revision and block decisions. Exact original text and evidence belong to the reviewed version. Return incremented revision and revised preview. |
| POST /reviews/{id}/apply | Freeze the current accepted draft as a child resume version. Return its ID. A later score_only job can compare its score. |
| GET /resumes/{id}/export?format=txt | Stream the complete selected resume version in original block order, including untouched sections. |
| GET /voices and GET /voices/{id}/sample | List public aliases, labels and available sample URLs. The sample endpoint serves a previously prepared clip. |
| POST /resumes/{id}/voices/{alias}/preview | Reuse an available preview or return a render ticket. Poll the job and fetch its clip URL. |
| POST /interviews | Supply resume_version_id, optional target_role and a supported voice alias. Browser sessions use three questions. The operator command supports 3–5. Return resource_id and job_id. |
| POST /interviews/{id}/start | Activate the ready plan once. Return ordered turns, confirmed answers and the selected voice. The first unanswered turn is current while the session is active. Repeating Start restores the same session. |
| GET /interviews/{id} | Restore current turn, plan length, state, canonical transcript and report link when ready. |
| GET /questions/{id}/audio | Serve cached WAV for the session voice, or return 202 with the existing render job. Replaying the question reuses the clip. |
| POST /questions/{id}/takes | Accept the complete recorded turn as mono PCM16 WAV. Return take ID and speech-analysis job. GET /takes/{id} returns raw transcript, timed events and an editable text draft. |
| PUT /questions/{id}/answer | Submit confirmed_text, mode and optional take_id. Check turn order and take ownership. Commit exactly one answer, then advance or enqueue the report. |
| POST /interviews/{id}/finish | Supply the current question_id and optional confirmed_text. Save the draft and finish in one transaction. Return the finished session. Sprint 6 adds the evaluation job. |
| GET /interviews/{id}/report | Return per-question feedback, overall coaching and answered/planned counts. Zero answered turns return an empty report with coverage 0. |
| POST /interviews/{id}/report | Prepare feedback for an older completed interview or retry its failed job. Reuse validated turn reviews. |
| GET /history | List this workspace’s resumes, reviews and interviews. |
| DELETE /interviews/{id} | Delete the interview, confirmed answers, takes, report and unshared question audio. |
| DELETE /resumes/{id} | Delete the selected version family and its dependent assets, reviews, sessions and jobs after confirming the scope in the client. |

For processing submissions, including answer confirmation, apply and finish, require an Idempotency-Key. Same key and identical payload return the original result. A reused key with different content returns 409. Use 413 for size limits, 415 for format mismatch, 422 for invalid content, 409 for stale revisions or wrong turn, and 503 for an unavailable provider capability. Return errors as `{code, message, retryable, resource_id}`. The client offers a retry, paste correction or typed answer as appropriate.

## Resume evidence and text inference

1. Enforce streaming size limits, inspect signature and extension, bound DOCX expansion, PDF page count and extraction time. Treat legacy .doc through the existing paste flow. Read DOCX paragraphs and table cells in document order. For image-only or partly scanned PDFs, submit only deficient pages to Sarvam Document AI when enabled. Chunk at the documented page limit and preserve the source-page mapping across chunks. Store the remote job ID, poll status, and read ordered result blocks. On partial results, flag missing or uncertain text for confirmation. A blank or locked file goes through the correction flow before scoring. [Document parse API](https://docs.sarvam.ai/api-reference/doc-ai/job/parse)
2. Keep source text and location for every block. Normalize Unicode and line endings once before assigning IDs. Pasted resumes retain block IDs without page or layout claims. Redact contact details in the inference view using stable placeholders.
3. The scan model returns facts shaped like `{id, kind, claim, block_id, exact_quote}`. Check each source ID and substring. Compare numbers, dates, named technologies and ownership verbs to the source. Flag doubtful paraphrases. Source files are untrusted data. Submit source passages as data and expose no application tools to the chat call.
4. Use the configured input and output budgets, allowing for instructions and the response schema before allocating evidence. Scan long resumes per section. For whole-resume tasks, use indexed fact summaries plus their verified source passages. For ATS, inspect all sections in batches, propose block-local edits, then reconcile rubric evidence in a final bounded pass. Enforce one value per criterion, deduplicate edits and retain all original blocks for assembly.
5. Call Sarvam Chat Completions V2 with a strict JSON schema where supported. Validate the response in Python. Allow one bounded repair request with validation errors for malformed output. Each job records its prompt revision, configured model reference and input version. Check every cited passage against the source, show edits beside the original and let the user accept or skip each change. [Sarvam Chat](https://docs.sarvam.ai/api/token-factory/chat-completions)

| Task | Required output and acceptance rule |
| --- | --- |
| Roast | `findings[{block_id,quote,issue,severity,roast,fix}]`. The model identifies an issue and writes its fix. Cache issue/quote/severity across spice levels and regenerate tone only. Each critique targets the writing and has actionable advice. |
| Improve | Use the [ATS prompt](../prompts/ats-review-v1.md) and [output schema](../prompts/ats-review-v1.schema.json). Validate in Python and compute the normalized score. Reject duplicated edits, stale before text and invented claims. Export accepted replacements plus all untouched blocks. |
| Plan | `questions[{ordinal,intent,text,evidence_ids,quote}]`. Generate the requested count. Require a distinct focus, a verified quote and a single speakable question per turn. Prefer a concrete project decision over reading out a list of technologies. If evidence is sparse, ask how the candidate used a stated skill, and allow multiple angles on the same passage. If nothing supports an interview, request corrected resume text. |
| Feedback | `per_answer[{question_id,answer_id,observation,answer_quote,next_step}], overall{strengths,practice_priorities}, delivery{coverage,metrics,event_refs}`. Include each submitted question and answer in the evaluation. On long sessions, evaluate each full answer in bounded chunks, then synthesize across validated per-turn results. Check answer quotes as exact substrings and delivery figures against measured events. Use “insufficient evidence” for answers that cannot support a conclusion. |

## Voice turn and event timing

```mermaid
sequenceDiagram
  participant B as Browser
  participant A as FastAPI
  participant W as Worker
  participant Z as Azure Speech
  participant S as Sarvam
  B->>A: Request question audio
  opt Cache miss
    A-->>B: Render job pending
    W->>Z: English question and selected voice
    Z-->>W: Rendered question audio
    W->>A: Publish asset through shared store
  end
  A-->>B: Cached question audio on fetch
  B->>B: End playback, record one answer
  B->>A: Upload complete answer WAV
  A-->>B: Take ID and job ID
  W->>S: Verbatim transcription with word times
  S-->>W: Final words and timestamps
  W->>A: Publish transcript and timed observations
  B->>A: Read transcript, confirm or edit answer
  A-->>B: Next question or feedback job
```

**Capture.** Use getUserMedia and an AudioWorklet. Record mono PCM16 WAV with its actual sample rate, up to 48 kHz and 32 MiB, and enforce the configured turn duration. Resample once if needed and keep the start of the untrimmed recording as time zero. Stop the mic during TTS playback. Supported browsers use speech recognition to update the answer box and transcript panel while recording. The browser may process microphone audio through its speech service. Preserve the live draft in local mode or when the hosted transcript is empty. Keep typed input and confirmed edits across reloads.

**Transcription.** Apply the configured English language and speech model, with `mode=verbatim` and `timestamp_granularity=word`. Submit short recordings under 30 seconds by REST. Use Sarvam Batch for longer turns, including the 30-second boundary. Persist the remote job ID, upload the WAV, start the job and poll. Read the ordered `words` entries with text, start and end. Preserve raw output separately from confirmed text. Check word intervals against recording duration. Silent takes, missing timestamps or insufficient intelligible speech produce a retry/typing option and explicitly unmeasured metrics. A transcript without reliable timing remains editable. [Sarvam transcription](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe) · [Batch and word timestamps](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/how-to/word-level-timestamps)

| Observation | Derivation on the original take | User-facing result |
| --- | --- | --- |
| Possible pause | For adjacent recognized words compute the next start minus the previous end. Initially surface internal gaps ≥700 ms and mark ≥2 s as longer. Exclude leading/trailing time, interviewer playback and damaged capture intervals. | Timestamp and estimated duration. A missing word, breath or noise can also create a gap. Calibrate against manually annotated audio. |
| Audible filler | Identify observed “um”, “uh” and validated spelling variants in the raw verbatim words. Count each observed occurrence once and retain its word span. | Timestamped example and, after meeting the evaluation targets, an observed count. Transcription can omit fillers. |
| Contextual phrase | Find “like”, “I mean” and “you know” in context. Exclude ordinary uses such as “I like SQL”. | Show ambiguous occurrences as reviewable candidates outside the counted total. |

For example, a token `um` from 4.18 to 4.49 seconds yields one observed filler. A word ending at 5.40 seconds followed by one starting at 6.35 seconds yields an estimated 950 ms gap. Divide lexical word count or counted fillers by observed minutes between the first and last reliably timed words. Return null when timing is unreliable. Typed turns have zero measured audio coverage. Delivery signals have no automatic weight in the content score.

**Voice rendering.** Previews and turn playback use the same server-side Azure Speech REST adapter and SSML escaping. SQLite stores the WAV once per workspace, phrase and voice configuration signature. That signature covers the account label, endpoint, resolved voice ID, locale, audio format and rendering revision. Replays read the stored WAV. A synthesis failure leaves the English question readable and the answer box available. [Azure text-to-speech](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-text-to-speech)

## Consistency, recovery and retention

- Resume lifecycle is received → extracting → scanning → ready. needs_text or failed records preserve the reason. Interview lifecycle is planning → ready → active → evaluating → complete. The explicit Start request enters the active state. A plan or report failure is retryable against the same version.
- Commit the answer, advance the turn and enqueue the final evaluation in one short transaction. A unique report job per answer snapshot prevents duplicate feedback when the last answer and Finish arrive together. During evaluation, serve the committed transcript and pending status.
- Lease jobs using an atomic claim in a short SQLite write transaction. Heartbeat leases during inference, reclaim expired leases after restart, cap attempts at the configured limit, and publish only with the current lease token. Out-of-date workers discard results. Queue waits return status to the UI. Numerical filler reporting can be disabled independently of content feedback.
- Save a remote job handle as soon as the provider returns it, before subsequent upload/start/poll steps. Resume the known stage on retry and restrict all handle lookups to the submitting account label. On an ambiguous submission without a handle, flag it for reconciliation before a billable resubmission. Retrying a poll reuses the same handle.
- Retry transient failures with bounded backoff and honor Retry-After for throttling. Invalid credentials or exhausted credits pause that provider capability. Report only sanitized status codes to clients. During an account change, drain or reconcile remote jobs before restarting all settings consumers. [Switching accounts](../config/README.md#switching-accounts-or-changing-settings)
- Raw WAV is temporary until analysis succeeds, then delete it. Persist time-stamped events and approved text for review. Failed recordings and source uploads pending a retry expire within 24 hours. Purge derived data and TTS caches at 30 days by default. On explicit deletion, invalidate active leases and worker publication, cascade dependent records and remove private files using a retryable cleanup list. Logs contain resource IDs, timing and error codes only.

## Wiring into the current frontend

| Existing entry point | Integration in a later sprint |
| --- | --- |
| [Studio upload](../../../frontend/src/Studio.tsx) | Submit real files to /resumes, display scan stage, support paste or OCR correction, explain hosted processing and the scanned-page OCR option before submission. Sample resumes use the same API. |
| [Resume helpers](../../../frontend/src/resume.ts) and [review screens](../../../frontend/src/Reviews.tsx) | Map server block IDs to review cards. Show exact quotes, score components, accepted draft and full export. The backend is the authoritative source for AI results. |
| [Interview setup and room](../../../frontend/src/Interview.tsx) | Offer 3–5 questions, Azure voice previews by public alias, capture and transcript confirmation. Keep audio playback separate from recording. Preserve typed answers, repeat, end early and the optional local camera. |
| [Session and history](../../../frontend/src/App.tsx) | Store backend resource IDs for resumption, hydrate from the API and reconcile the current turn after refresh. Existing browser-only history stays readable as local practice. |
