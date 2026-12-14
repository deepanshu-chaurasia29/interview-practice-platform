# Prepbit backend design

**Decision.** Use Azure AI Speech for the English interviewer's voice and Sarvam for resume understanding, reviews, interview questions, candidate transcription and final feedback. Python/FastAPI, one worker, SQLite and private files run on the existing development machine. The models run at the providers.

| Document | What it covers |
| --- | --- |
| [High-level design](architecture/HLD.md) | Provider boundaries, data flow, English voices, costs and degraded operation |
| [Low-level design](architecture/LLD.md) | HTTP contracts, adapter responsibilities, speech measurements, job recovery and frontend integration |
| [Private configuration](config/README.md) and [settings template](config/settings.example.toml) | One private file for both provider accounts, model and voice selection, database, asset storage, server origins and limits. Includes the account-switch procedure. |
| [ATS prompt](prompts/ats-review-v1.md) and [response schema](prompts/ats-review-v1.schema.json) | Evidence-based rubric, suggested edits and score calculation |
| [Sprint plan](planning/sprints.md) | Implementation order, acceptance tests and provider integration checks |

**Cost.** The default development host and SQLite require no hosted database or server subscription. Sarvam consumes credits and Azure Speech has a free tier with a monthly allowance. A session can incur provider charges after the applicable free allowance on a paid plan. Monitor each provider separately. The ₹49 interview option is a product price for a future payment flow. [Sarvam pricing](https://docs.sarvam.ai/api/getting-started/pricing) · [Azure Speech pricing](https://azure.microsoft.com/en-in/pricing/details/speech/)

**Delivery stage.** Sprints 1–6 connect resume uploads and revisions to interview questions, confirmed answers, speech observations and saved final feedback. The local workflow and simulated provider integrations have been exercised. Live provider quality and speech calibration still need verification. [Run the backend locally](../README.md)
