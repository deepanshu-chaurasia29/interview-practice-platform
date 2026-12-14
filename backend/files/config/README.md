# Private backend configuration

**One private file per deployment supplies every process.** On the Windows development host the canonical location is `%LOCALAPPDATA%\Prepbit\config\settings.toml`. It lives outside the checkout, the web root and the database. The [example](settings.example.toml) specifies the shape and suggested public defaults. Its credential and installation-specific fields are blank. For a hosted deployment, mount the same private file and set one server-side locator, `PREPBIT_SETTINGS_FILE`, to its absolute path. The locator contains only a path.

## Prepare the private file

From the project root, the following PowerShell commands create a private copy only if it does not already exist. Populate it using a local editor. Restrict the directory and file permissions to the service identity or current Windows user and system administrators. Keep it out of shared folders, build contexts and support bundles.

```powershell
$settingsDir = Join-Path $env:LOCALAPPDATA 'Prepbit\config'
$settingsPath = Join-Path $settingsDir 'settings.toml'
if (!(Test-Path -LiteralPath $settingsPath)) {
    [System.IO.Directory]::CreateDirectory($settingsDir) | Out-Null
    [System.IO.File]::Copy((Resolve-Path '.\backend\files\config\settings.example.toml').Path, $settingsPath, $false)
}
```

| Group | Supply once | Consumers |
| --- | --- | --- |
| `server` | Local API origin including its listen port, and the development UI origin | API binding, write-origin checks and the launcher that configures the development proxy |
| `storage` | Absolute SQLite file path, private asset directory and retention periods | The API, worker, migrations and cleanup command share the same database and asset store. Use TOML literal strings with single quotes for Windows paths. |
| `sarvam` | Account label, key, API base, chat and speech model IDs, English language code and OCR switch | One server-side client factory supplies resume scanning, reviews, question planning, speech recognition and final feedback. |
| `azure_speech` | Resource label, key, matching region, regional endpoint template, default voice alias, catalog and audio format | The server-side Azure Speech REST adapter uses the configured resource to check the voice catalog and render audio. |
| `limits` | Worker concurrency, per-call timeout, retry ceiling, answer duration and token budgets | Worker scheduling, browser-facing constraints, request validation and provider calls |

## Loading contract

- The settings loader resolves the locator at startup and parses TOML into validated settings for the process. The template is used only to initialize the private file. The `--local` development switch supplies in-memory credential placeholders and disables external provider requests. Live-enabled commands validate all provider fields.
- Before accepting work, require populated keys, region, account labels, allowed English speech locale and valid voice aliases. Check positive limits, a supported audio format, an HTTPS provider base, a valid local listen origin, writable storage and a default voice present in the catalog. Report invalid field names only. A missing or invalid file stops startup before any external call.
- Same-origin browser requests use relative application routes. In development the launcher supplies the proxy target and UI origin to the Vite **server process** from these settings. Browser assets receive only public voice aliases, labels, supported limits and relative playback URLs. Keep keys, connection details, provider job handles and private settings out of client build variables, responses, exception traces and logs.
- All startup commands resolve the same private file, including migrations and tests that exercise the real services. Automated tests use a temporary file selected through the same locator and synthetic credentials. Health checks report readiness or the failing component.

## Switching accounts or changing settings

1. Pause new provider work. Finish outstanding calls and collect pending Sarvam OCR and transcription jobs under the original credentials. For an unresolved submission, record its state for reconciliation. A job handle is scoped to the account that created it.
2. Edit the private file once. For Sarvam, replace the key and account label when changing accounts. For Azure, replace the key, resource label and matching region. Keep a label stable when renewing a key for the same account or resource. Storage and browser workspace identity are configured independently.
3. Restart the API, worker and development launcher together so they pick up the same snapshot. Existing sessions retain their chosen voice alias. Resolve supported aliases against the new catalog and let the user choose again if an alias was removed.
4. Verify one synthetic question, a short timestamped recording and a voice preview with the new settings. An unfinished remote job retains its original account label. Surface it for recovery or explicit resubmission from the retained input. Never poll its handle on the new account. Resume the queue after the checks pass.

For a quota or credit exhaustion response, pause that capability and show the available text or typed-answer path. Account changes are deliberate operator actions. Keep usage totals attributable to each account or resource, and inspect that account's current allowance before resuming.
