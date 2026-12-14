# Evaluating English speech

The worker accepts a complete mono PCM16 WAV from the current interview turn. Hosted recordings under 30 seconds use REST. Recordings of 30 seconds or longer use the batch workflow. Each result retains the raw transcription and word times independently of the text the candidate confirms. A missing or inconsistent sequence of timestamps leaves delivery unmeasured. [Sarvam word timing](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/how-to/word-level-timestamps) · [Sarvam batch workflow](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/batch-api)

## Local verification

The synthetic English fixture has eight words. The expected results are two possible fillers, an internal gap from 0.90 to 1.60 seconds and one contextual phrase. “I like SQL” produces no contextual candidate. A separate test covers missing, mismatched, negative and out-of-range times. Batch tests use a simulated storage service and resume polling across worker instances. The local browser check uses simulated devices.

### Synthetic latency checks

The local timing run measured upload through retrieval of a completed result, using generated WAV files, a disposable SQLite workspace and an HTTP provider double. Batch jobs reported one running poll before completion. The measured time includes the scheduled polling delay. Live network and model latency still need measurement.

| Recording | Route | Trials | Median | p95 |
| --- | --- | ---: | ---: | ---: |
| 15 seconds | REST | 5 | 63 ms | 78 ms |
| 30 seconds | Batch | 5 | 4,156 ms | 4,187 ms |
| 60 seconds | Batch | 5 | 4,156 ms | 4,157 ms |

## Human holdout

Obtain consent for recording, provider processing and evaluation. Collect at least 30 minutes from six speakers and annotate at least 50 audible “um/uh” events. Include Indian English, clean and noisy microphones, technical terms, breaths, silence and ordinary uses of ambiguous phrases. Assign each speaker to tuning or holdout before adjusting detection. Have a second listener resolve uncertain annotations. Keep the recordings and transcripts in the private evaluation directory chosen by the operator.

Create one JSON object per recording in a private JSON Lines file. Use the following fields.

| Field | Value |
| --- | --- |
| `speaker`, `consented`, `split` | Pseudonymous speaker ID, boolean consent, and `tuning` or `holdout` |
| `condition`, `duration`, `latency_ms` | Recording condition, original duration in seconds and elapsed time from upload until the transcript is available. Include 15-, 30- and 60-second samples. |
| `reference.transcript`, `reference.technical_names` | Adjudicated verbatim text and optional list of technical names heard in the clip |
| `reference.events` | List of events with `kind` (`filler` or `gap`), `start` and `end` in seconds, and `text`. Use the audible filler label for filler matching. |
| `result` | The `result` object from the workspace's `GET /api/v1/takes/{id}` response, before candidate edits |

From the backend environment run `python -m prepbit.speech_evaluation <manifest.jsonl>`. This reads local data and prints aggregate metrics. Review clean and noisy WER independently, missed technical names, matched filler precision and recall, gap F1 and timing error, and latency by recording length. Manually review contextual examples and ordinary-use negatives. Enter holdout results and sample counts in the sprint plan before enabling any numerical coaching. [Acceptance thresholds](../planning/sprints.md#sprint-5--sarvam-speech-and-delivery-measurements)
