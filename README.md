# Prepbit

Prepbit turns a resume into a practice interview. Upload a resume, review the passages behind each question, and answer in English by voice or text. At the end, you get feedback on each confirmed answer and a list of things to practice next.

[Quick start](#quick-start) · [Live AI setup](#live-ai-setup) · [Architecture](#architecture) · [Azure deployment](backend/files/azure-deployment.md)

## What you can do

| Feature | How it works |
| --- | --- |
| Resume scan | Upload a PDF, DOCX or TXT file up to 5 MB, or paste text. Inspect the passages Prepbit selected from the resume. |
| Roast my resume | Choose Mild, Spicy or Scorched. Each critique includes a quoted passage and a suggested fix. |
| Improve my resume | Add an optional job description, review an ATS coaching estimate, accept or skip rewrites, and download the revised text. |
| Voice interview | Choose an interviewer, test your audio and optionally turn on a private camera preview. The free session includes three resume-based questions. |
| Transcript review | Watch words appear in the answer box on supported browsers. Edit the transcript before submitting, record again or type an answer. |
| Feedback and history | Review each answer alongside the question and resume evidence. Download feedback, reopen a report or resume an unfinished interview from the same browser workspace. |

The **₹49 interview** is a preview. Payment processing is not connected. The ATS estimate is a writing aid, and speech timing highlights possible fillers and pauses. Numerical delivery scores are disabled pending [evaluation with human recordings](backend/files/evaluation/speech.md).

## Quick start

Use **Python 3.12**, **Node.js 22.12+** with npm, and Git. The commands below use Windows PowerShell.

### 1. Get the code

```powershell
git clone https://github.com/deepanshu-chaurasia29/interview-practice-platform.git
Set-Location interview-practice-platform
```

If you already have the project, open a terminal in the directory containing `frontend` and `backend` and start at step 2.

### 2. Build the frontend and install the backend

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
py -3.12 -m venv backend/.venv
Set-Location backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m prepbit init-settings
```

`init-settings` creates a private configuration file outside the repository. It preserves existing settings.

### 3. Start the studio

```powershell
.\.venv\Scripts\python.exe -m prepbit studio --local
```

Open the address printed in the terminal, normally [http://127.0.0.1:8000](http://127.0.0.1:8000). This one command serves the built frontend and starts the API and background worker. Press **Ctrl+C** to stop them.

**Try a first session** using **Try a sample resume → AI voice interview → Start free interview**. Answer by voice or text, finish the session, then reopen the report from **History**.

Local mode uses rule-based practice feedback and browser voice features. It makes no backend calls to Sarvam or Azure. Browser speech recognition may still send audio to the browser vendor. Use typed answers to avoid that.

## Live AI setup

| Capability | Live provider |
| --- | --- |
| Resume analysis, roast, rewrites, questions and feedback | Sarvam Chat |
| Text recognition for scanned PDF pages | Sarvam Document AI, when enabled |
| Recorded answers and word timings | Sarvam Speech to Text |
| Interviewer audio | Azure Speech with Serena, Phoebe and Adam Multilingual |

1. Stop the local studio. Open the private settings file at `%LOCALAPPDATA%\Prepbit\config\settings.toml` on Windows.
2. Under `[sarvam]`, enter `account_ref` and `api_key`. Under `[azure_speech]`, enter `account_ref`, `key` and the Speech resource's `region`. Each `account_ref` is a label you choose.
3. From `backend`, validate the configuration and start the studio without `--local`.

```powershell
.\.venv\Scripts\python.exe -m prepbit check
.\.venv\Scripts\python.exe -m prepbit studio
```

Upload a new resume and look for **AI evidence scan**. Previously saved local scans stay local. The configuration check validates settings and storage. Live requests use provider quotas and can incur charges, including during a free interview.

For other systems, set `PREPBIT_SETTINGS_FILE` to the absolute path of a private TOML file. See the [configuration guide](backend/files/config/README.md) and [example settings](backend/files/config/settings.example.toml).

## Architecture

```mermaid
flowchart LR
    UI["React + TypeScript"] -->|HTTP| API["FastAPI"]
    API <--> DB[("SQLite")]
    Worker["Python worker"] <--> DB
    API <--> Files["Private file storage"]
    Worker <--> Files
    Worker -->|Live mode| Sarvam["Sarvam AI"]
    Worker -->|Live mode| Azure["Azure Speech"]
```

The API queues work in SQLite. The worker processes scans, reviews, audio and interview reports. The frontend checks job progress so it can reconnect after a page refresh.

| Directory | Contents |
| --- | --- |
| [frontend/src](frontend/src/) | React screens, recording controls and API clients |
| [backend/prepbit](backend/prepbit/) | FastAPI routes, worker, storage and provider integrations |
| [backend/files/prompts](backend/files/prompts/) | ATS review prompt and response schema |
| [backend/tests](backend/tests/) | Backend and integration tests |

## Development and testing

Run these commands from `backend`. For frontend hot reload, stop the built studio first and run the development launcher.

```powershell
.\.venv\Scripts\python.exe -m prepbit dev --local
```

Run the backend test suite and check the frontend build.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
npm.cmd --prefix ../frontend run build
```

With the studio running, open [health](http://127.0.0.1:8000/api/v1/health) to check the API and [readiness](http://127.0.0.1:8000/api/v1/ready) to check the database and worker. A ready studio returns `{"status":"ready"}`.

## Privacy and deployment

- Keep provider keys, SSH private keys, database files and personal resumes outside Git. Only the backend needs provider credentials.
- Live scans mask detected contact details in text sent to Sarvam Chat. Pages submitted for OCR can still show contact information. Live transcription sends recorded answers to Sarvam.
- The default workspace retention period is 30 days. Extracted text, transcripts and reports are stored on the backend. Use History to delete saved practice data.
- For a hosted demo, use HTTPS for microphone access and restrict access to protect provider credits. The [Azure deployment guide](backend/files/azure-deployment.md) covers the Ubuntu VM, systemd service, password protection and HTTPS proxy.

## Further reading

[Backend operations](backend/README.md) · [High-level design](backend/files/architecture/HLD.md) · [Low-level design](backend/files/architecture/LLD.md) · [Sprint plan](backend/files/planning/sprints.md)
