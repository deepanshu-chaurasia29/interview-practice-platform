# Prepbit implementation sprint plan

Plan for one developer and roughly one working week per sprint. This is an estimate. The first release is a working single-host application with a free three-question English interview. The ₹49 option stays visible for a later payment release. Complete each sprint's acceptance checks before its dependent work begins. Use synthetic resumes, consented recordings and test doubles for routine checks. Reserve live provider calls for the integration checks below.

| Sprint | Dependencies | Demonstration |
| --- | --- | --- |
| 1 · Settings and provider access | Development machine and authorized provider resources for live checks | The API and worker use one private configuration. A synthetic question, transcript and English voice preview succeed. |
| 2 · Upload and evidence | 1 | An uploaded resume becomes a validated, source-linked profile. |
| 3 · Roast and improvement | 2 | The user receives a critique, an explainable ATS score, editable suggestions and a revised export. |
| 4 · Questions and interviewer voice | 1–2 | A three- to five-question interview plays the candidate's selected Azure English voice and accepts typed answers. |
| 5 · Speech and filler measurements | 1 and 4 | A recorded answer yields an editable verbatim transcript and timed observations. |
| 6 · Feedback and release | 3–5 | Full and partial sessions produce evidence-backed reports. Recovery, deletion and account changes work end to end. |

## Sprint 1 · Settings and provider access

**Implementation status.** The [backend](../../README.md) runs locally with verified API readiness, worker lease recovery and same-origin proxying. Automated checks exercise both account profiles and provider contracts with synthetic inputs. Real provider checks passed with synthetic inputs. See the [live integration check](#live-integration-check).

- Implement the [settings contract](../config/README.md), FastAPI health/readiness, SQLite migrations, durable worker leases and the same-origin dev launcher. Inject the same settings object into each process's components. Connect Sarvam chat, OCR and speech through one provider configuration and Azure Speech through its resource configuration.
- Query the Azure Speech resource's regional voice list for all configured IDs, then synthesize the same English question with each configured voice. If a voice is unavailable, report it and check the region before enabling it. Run a synthetic Sarvam chat request, one scanned page and a short English recording with word times. Record latency and billed units where available.
- **Acceptance.** Blank keys or invalid settings fail with field names only. With temporary profiles A and B pointing to different test doubles and storage, restart against each and confirm chat, OCR, ASR, previews, database and server all use the selected profile. Search built client assets, error responses and logs for test credential markers. All checks pass with zero matches. Live credentials stay in the private file.

## Sprint 2 · Resume upload and scan

**Implementation status.** Studio upload, sample and paste use the backend scan job. The local evidence index, versioned corrections, source locations and workspace isolation have automated coverage. Local provider doubles exercise Sarvam OCR and structured chat, including partial OCR and rejected citations. Live verification included a one-page OCR check and a multi-section sample scan. See the [local walkthrough](../../README.md#try-the-resume-scan).

- Implement workspace ownership, size/signature checks, PDF/DOCX/TXT extraction, contact masking, Sarvam Document AI for scanned pages, the paste/correction path and immutable resume versions. Explain what is sent before submission.
- Send the indexed evidence to Sarvam Chat, verify block IDs and exact quotes, expose progress to Studio and remove successful source uploads. Use the same path for the sample resume.
- Connect Studio's browse, drop and paste handlers to the upload job. Replace the browser-only processing notice at this cutover. Handle pending, ready, needs-correction and failed states before allowing a review or interview.
- **Acceptance.** Cover native, mixed and image-only PDFs, a DOCX table, TXT, pasted text and locked, empty or oversized files. A long document retains its final page. Partial OCR results identify missing pages. An OCR outage permits manual correction. Workspace isolation and worker restart tests pass.

## Sprint 3 · AI roast and improvement

**Implementation status.** Roast and Improve consume the ready Sprint 2 scan through the Sprint 1 worker. Source-linked findings, score breakdowns, revision-checked decisions, saved drafts, TXT exports and rescoring work locally. The hosted Sarvam request and validation path has synthetic coverage. The live test produced cited findings, suggested edits and an export. The rubric has no external ATS validation.

- Generate the critique, supporting quote and actionable fix. Keep the same issue across Mild, Spicy and Scorched tones. Use the [ATS prompt](../prompts/ats-review-v1.md) and [schema](../prompts/ats-review-v1.schema.json) with the Sarvam adapter. Compute the total in code.
- Replace the rule-based findings in the existing Roast and Improve screens with server results keyed by stable block IDs. Wire accept, skip, manual edit, versioned apply, TXT export and score-only review of the accepted draft.
- **Acceptance.** The worked example scores 67/100. Test with and without a job description, for pasted and file inputs. Reject fabricated metrics, foreign block IDs and stale text. Accepting one edit changes only that block in the export. Review 20 varied critiques for specificity and fidelity.

## Sprint 4 · Question plans and Azure interviewer voice

**Implementation status.** The room uses the saved resume version, workspace and worker from earlier sprints. The browser flow covers three questions, refresh, typed answers and early finish. Integration tests exercise four- and five-question plans, both configured voice aliases, cached replay and typed continuation after a speech service failure. Both configured voices returned audio in the live check. The human listening assessment remains open. [Try an interview](../../README.md#try-an-interview)

- Generate and validate distinct 3–5-question English plans grounded in the scan. Persist role, plan and selected voice alias. Implement start, restore, typed submission and early finish.
- Replace the device voice picker with the backend's public voice catalog. Play Azure audio for both the setup preview and room playback. Keep the chosen alias through refresh and cache the first render for replay. Display the question immediately if audio is unavailable.
- **Acceptance.** Run the free three-question flow through the UI and four- and five-question sessions through the integration client. Check that a free browser request cannot raise its question limit and the ₹49 option cannot initiate checkout. Repeat and refresh advance a turn only after one confirmed answer. Evaluate each configured voice on ten technical questions, including project names and acronyms. Target median clarity ≥4/5 per voice. A cached repeat makes zero new Azure calls. An exhausted Azure quota still permits a typed session.

## Sprint 5 · Sarvam speech and delivery measurements

**Implementation status.** Recorded answers, editable transcripts, auditable word spans, possible pauses, batch recovery and typed fallback are implemented. Local checks exercised a simulated microphone, denied access, desktop and narrow mobile layouts, and short and batch API doubles. A synthetic eight-word transcript produced two filler candidates, one internal gap and one contextual phrase. The ordinary use of “like” was excluded. These checks verify the pipeline. Human evaluation currently has **0 speakers, 0 minutes and 0 annotated events**. Live synthetic timings are below. Human accuracy tests, latency distributions and numerical coaching remain pending. [Evaluation procedure](../evaluation/speech.md)

- Show live text using browser speech recognition while capturing one WAV per spoken answer. Start capture after question playback and stop it before repeat or navigation. Request English verbatim recognition with word timestamps and derive observed fillers and internal gaps. Test short REST submissions, the 30-second switch to Batch and recovery from pending jobs. Let the candidate correct the transcript. Exercise microphone denial, typed answers, optional camera self-view and a long transcript on desktop and mobile.
- Collect at least 30 minutes of consented English audio from six or more speakers, including Indian English, varied microphones, ordinary uses of “like”, breaths, silence and short fillers. Include at least 50 annotated “um/uh” events. Hold out speakers from tuning and have a second listener resolve ambiguous labels.
- **Acceptance.** Record actual results and sample counts by condition. Enable numerical delivery coaching only for signals meeting the corresponding targets. Keep uncertain signals labeled as candidates. Typed responses produce content feedback with unmeasured delivery.

| Signal | Hold-out measurement | Initial target |
| --- | --- | --- |
| Transcript | Word error rate on clean recordings, separate noisy-English results and technical-name errors | ≤15% word error rate on clean audio |
| Audible “um/uh” | Same-label one-to-one event match within 250 ms of human-labeled onset | Precision ≥0.90 and recall ≥0.75 for counted labels |
| Internal gaps ≥700 ms | Human-marked quiet gaps with both boundaries within 250 ms. Include examples where omitted words create false gaps. | F1 ≥0.85 and median absolute boundary error ≤150 ms for matches |
| Contextual phrases | Review ambiguous phrases and ordinary-use negatives | Every displayed example has source words and timing. Ambiguous cases are uncounted. |
| Recovery and latency | Measure median/p95 for 15-, 30- and 60-second answers, including upload and batch polling | Silence, missing times and disconnects produce an explicit status or typed fallback. |

## Sprint 6 · Final feedback and release

- Evaluate every confirmed answer against its question, then compose a session report with quotes, specific next steps, measured delivery coverage and answered/planned totals. Implement history, expiration and explicit deletion.
- Connect the feedback and history screens to the saved server report. Restore an active turn from its resource ID on refresh. Keep legacy browser-only sessions readable and require explicit upload before processing their resumes remotely.
- Exercise restart during OCR, batch transcription and feedback, concurrent finish/answer, provider throttling, ambiguous submissions, exhausted credits, failed synthesis and rejected model output. Reuse existing jobs and completed assets. Check private-file settings for storage, origins, accounts and credentials across launch commands.
- **Acceptance.** Run the full path against test doubles, then one authorized live session through both providers. Roast, improve, export, complete a five-question voice interview, reopen the report and delete it. Cover a typed turn, zero answers and early finish. Exercise an account change with a pending provider job. After restart, a new job uses the new account, an old handle stays scoped to the old account, existing local history remains accessible, and no secret appears in the browser. Compare provider usage to the expected requests and cached replays.

**Local implementation and verification.** The feedback worker reviews each confirmed answer, validates its cited passage, then selects strengths and next steps for the session. Reports, active sessions, resume reviews and version families are available through workspace history. The built frontend, API and worker can be started together with `python -m prepbit studio --local`. [Local walkthrough](../../README.md)

The release fixture runs a scan, roast, ATS review, accepted revision and export before the interview. With simulated providers, five questions produced five question audio renders. Four recorded turns supplied word timings and one answer was typed. The feedback adapter made five validated answer reviews and one summary request. Reopening the report reused the saved result. The live check below records separate observations from real provider calls. [Integration tests](../../tests/test_feedback.py)

### Live integration check

On 13 December 2026, the worker called the configured Sarvam and Azure accounts using synthetic data in a disposable database. The private settings select `sarvam.chat_model` (sarvam-105b), `sarvam.speech_model` (saaras:v4), `azure_speech.region` and `azure_speech.voices` (Phoebe and Adam Multilingual). No credentials were present in the built frontend.

- Azure returned both English voice previews. Sarvam completed structured chat, word-timed transcription and one scanned page. Prepbit now normalizes the Azure region, sends a compatible ATS schema and resolves AI-selected resume citations from the original text.
- The API and worker completed a scan, roast, ATS review, accepted edit, draft rescan, text export and five-question Phoebe interview. Four spoken turns had word timings and one was typed. Cached question replays reused the audio. The final report cited all five confirmed answers and took 6.23 seconds including a retry.
- Chrome completed a three-question free interview with Adam on the sample resume. The browser resumed from history, reloaded the report and downloaded it. The same sample returned 12 cited passages, five findings and two suggested edits. A separate Phoebe session used synthetic microphone input with browser recognition disabled. The server transcript appeared in the answer box after recording, and the early-finish report cited the corrected answer. All three reports reopened after restart and were deleted with their test resumes.
- Three short recordings took 0.62–0.66 seconds each in the worker. A 32.85-second batch took 5.77 seconds including polling. One scripted filler and one inserted gap were flagged. The four generated clips had two word substitutions across 124 reference words after case and punctuation normalization. This sample cannot establish accuracy on human speech.
- Development and verification together used approximately 18,394 input and 19,725 output tokens across 48 measured chat responses, 56.45 seconds of submitted speech including the preview, one OCR page and 1,669 Azure text characters. Totals include diagnostics, repairs and generated test answers. Provider invoices and credit balances were not inspected.
- Some initial schema and citation requests failed, and some generations needed a retry. The worker still rejects invalid evidence. Manual voice and coaching evaluations, testing with human speakers and payment integration for ₹49 remain open.

**Release handoff.** Supply one documented startup sequence that validates the private settings, applies database migrations, serves the built React app and starts the worker. On the target machine, start from an empty database, complete the free interview using the sample resume and listen to each selected voice in a separate session. Restart both processes and reopen the reports. Record which checks ran against live services, measured speech quality and any limits on reporting fillers. This is the point at which the integrated platform is ready to use.
