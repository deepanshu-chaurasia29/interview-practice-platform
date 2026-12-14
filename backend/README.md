# Prepbit backend

The studio uploads resumes to FastAPI. A SQLite-backed worker extracts the document, builds a cited profile, runs resume reviews and prepares interview questions. The interview room restores its plan, voice choice and confirmed answers from the backend. Finishing a session saves a report that you can reopen from History.

## Run locally on Windows

Run these commands from the project root. The Python environment and frontend dependencies are already installed on this machine. On a fresh checkout, install frontend dependencies with `npm ci --prefix frontend`, create a Python environment with `py -3.12 -m venv backend/.venv`, and install `backend/requirements.txt` using that environment.

```powershell
npm.cmd --prefix frontend run build
cd backend
.\.venv\Scripts\python.exe -m prepbit init-settings
.\.venv\Scripts\python.exe -m prepbit studio --local
```

Open the Studio address printed by the launcher. It serves the built frontend and starts the API and worker using the private settings. Ctrl+C stops both processes. The next launch can reuse the build. Local mode uses the configured database and files and works without provider credentials. For frontend development with automatic reload, use `python -m prepbit dev --local` in the backend environment.

From another terminal in `backend`, verify a full queue round trip. Readiness becomes available through the same studio origin at `/api/v1/ready` once a worker has checked in.

```powershell
$jobId = .\.venv\Scripts\python.exe -m prepbit probe --local
.\.venv\Scripts\python.exe -m prepbit job $jobId --local
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

A completed probe reports `succeeded` and a successful storage check. A probe queried immediately can still be queued. The test suite creates disposable profiles, exercises the actual development stack when frontend dependencies are available, and uses HTTP test doubles for provider requests.

## Run with live providers

With the private settings populated and the frontend built, run this from `backend` in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m prepbit studio
```

Open the printed Studio URL. The same command starts the frontend, API and worker. Select **Try a sample resume** or upload a new file. **AI evidence scan** confirms the hosted path. A previously saved local scan stays local. Use **AI voice interview**, choose a voice and select **Start free interview**. The free plan skips checkout. Hosted requests still use the provider accounts. See the [live test results](files/planning/sprints.md#live-integration-check).

## Try the resume scan

Open the printed Studio address and select **Try a sample resume**. Expand **Local evidence scan** to see extracted passages and their source locations. Browse, drag and drop, and paste use the same worker. Local mode handles selectable PDF text, Word paragraphs and tables, and UTF-8 text. An image-only, partially readable or locked document opens the correction form. Pasting the complete text creates a new version. You can refresh the tab during a scan to reconnect to its job.

For developer access, first call `POST /api/v1/workspaces` and retain its cookie. Submit a multipart `file` or JSON with `text` and `filename` to `POST /api/v1/resumes` with an `Idempotency-Key`. Poll `GET /api/v1/jobs/{job_id}` and fetch its `result_url`. A finished scan returns `ready` or `needs_text` with the affected pages. Post corrected JSON to `/api/v1/resumes/{id}/corrections` with a fresh key. The worker clears the input file on terminal completion. The extracted text and citations remain available to the workspace.

Hosted scans use Sarvam Chat for evidence selection. The worker checks every quoted passage against its source. If document OCR is enabled, it submits only PDF pages with insufficient native text to [Sarvam Document AI](https://docs.sarvam.ai/api-reference/doc-ai/job/parse). Azure Speech is independent of the upload pipeline. Use local mode until live testing is authorized.

## Try an interview

Start the local stack, open the Studio address, choose **Try a sample resume** and then **AI voice interview**. Select a voice and start a free session. Each of the three English questions has a passage from the selected resume version. Submit an answer, refresh the room and check that the same session resumes. **End interview** can include your current draft. Completing the last answer opens the transcript and local practice feedback.

For a live interview, use the hosted stack and upload your resume. The default interviewer is Serena Multilingual. Phoebe and Adam remain selectable. Choose **Test sound** to hear the selected Azure voice before starting. Sarvam transcribes each recording after you stop. Review names and technical terms before submitting. If Sarvam returns no transcript, record again or explicitly switch to a typed answer. Hosted feedback reports provider and evidence errors so that saved answers can be reviewed without switching to local feedback.

Local mode generates questions from the saved evidence and can read them with an installed English device voice. Hosted mode uses Sarvam for the plan and Azure Speech for the selected interviewer's preview and questions. The first successful render is cached for repeat playback. Typing works when audio is unavailable.

Choose **Record answer** and speak. In supported browsers, live English text appears in **Your answer** and the transcript panel. The browser may send audio to its speech service, including during local practice. Choose **Stop recording** to review and edit the answer. Local mode keeps the browser text. Hosted mode uses the Sarvam transcript when available. If live transcription is unavailable, you can still record, replay and type.

Refresh resumes processing of a submitted recording. Word timings and possible speech patterns come from the original Sarvam recognition. The worker releases the recording bytes on terminal completion. The browser audio preview lasts until the turn ends, you switch to typing or you refresh.

The speech measurements still need evaluation with consented recordings. The app shows candidate examples and keeps numerical coaching disabled. [Speech evaluation](files/evaluation/speech.md)

The browser offers three questions. To exercise four or five as a local operator, run `python -m prepbit plan-interview <resume_id> --questions 5 --voice adam --local` in the backend environment. Use the returned job ID with the existing worker, then call `POST /api/v1/interviews/{resource_id}/start` with the original workspace cookie. The ₹49 option remains a preview.

## Read the final interview feedback

Answer the last question or choose **End interview**. The report shows the answered and planned totals. For each confirmed answer, you can see its question, a quote from your answer, the resume passage behind the question and a specific suggestion. The summary links strengths and practice priorities to question numbers. Ending early reviews the answers you confirmed. Ending before the first answer produces an empty report.

Local mode uses a question-specific practice rubric. The hosted path sends the confirmed answer text and relevant resume excerpt to the configured Sarvam chat model. Correcting a transcript changes the text used for content feedback. Possible fillers and gaps, when word timings are available, still refer to the original recording. Typed answers and manual transcripts receive content feedback. Human evaluation of speech timing and live feedback quality is pending.

Choose **Download feedback** to save the report as text. Open **History** in the same browser workspace to resume an active interview or reopen a finished report. A server interview completed before Sprint 6 offers **Generate feedback** when opened. Older browser-only practice stays in its own history list.

The worker saves validated reviews as it goes. If the provider outcome is uncertain, the report offers an explicit retry. A repeated provider request can use allowance. Reopening a finished report reads the saved data. Deleting an interview removes its answers, takes and report. Deleting a resume removes its whole version family and associated practice. The worker also clears expired workspaces.

## Try the resume reviews

After a successful scan, open **Roast my resume**. Switch spice levels to see different phrasing for the same cited finding and fix. **Improve my resume** shows the weighted ATS coaching estimate, its evidence, suggested replacements and the full draft. Add a job description to assess alignment. Accept, skip, edit or undo a suggestion. Decisions persist against this review and resume version.

**Download revised text** exports a saved version. **Score saved draft** evaluates the accepted text, and **Use saved draft in Studio** makes it available for another practice. The original version remains accessible. Downloaded text has no source-page layout, so its parseability criterion is unassessed.

Local scans use backend practice rules for these reviews and make no provider calls. Hosted reviews use Sarvam and report provider errors directly. Roast links each critique to its original passage. Improve scores the resume first, then requests rewrites separately for eligible passages. The score uses the checked-in ATS prompt and rubric. Legacy entries saved before the backend scan was introduced still open with browser-based reviews.

## Provider verification when ready

The [private settings guide](files/config/README.md) identifies the one file for provider accounts, regional voice choices, database, assets and server settings. `init-settings` supplies storage paths and preserves an existing file. Local-mode placeholders are held in memory. At live integration time, enter the Sarvam account label and API key, and the Azure Speech resource label, key and region in the private file.

An operator can then run `python -m prepbit smoke --live` with the backend environment. It checks the regional catalog, renders the same synthetic question with each configured voice, requests a structured interview question, transcribes the short synthetic clip with word times and parses a one-page synthetic scan when OCR is enabled. It reports elapsed times, submitted units and returned token usage. These requests consume provider allowances. Prepared voice clips are available from the configured API in live-enabled mode. Normal backend startup and health checks never run this exercise.

| Backend entry point | Purpose |
| --- | --- |
| `GET /api/v1/health` | Process liveness |
| `GET /api/v1/ready` | Database access and recent worker heartbeat |
| `GET /api/v1/voices` | Public aliases, labels, locales and available preview links |
| `GET /api/v1/voices/{alias}/sample` | Previously prepared audio for the selected profile |

Use `python -m prepbit --help` for independent API, worker, migration and job commands. See the [high-level design](files/architecture/HLD.md) for the full application.
