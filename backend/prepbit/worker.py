import signal
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from .providers import Providers, ProviderError
from .scan import scan
from .reviews import generate_review
from .interviews import plan_questions, synthesize
from .speech import BatchPending, transcribe_take
from .store import LEASE_SECONDS, Store
from .feedback import generate_feedback


def process(store, job, provider_factory=Providers):
    try:
        if job.kind == "storage_probe":
            with tempfile.TemporaryFile(dir=store.settings.storage.assets_dir) as probe:
                probe.write(b"prepbit")
                probe.seek(0)
                result = {"storage": probe.read() == b"prepbit"}
        elif job.kind == "resume_scan":
            result = scan(store, job, provider_factory)
        elif job.kind == "resume_review":
            result = generate_review(store, job, provider_factory)
        elif job.kind == "interview_plan":
            result = plan_questions(store, job, provider_factory)
        elif job.kind == "interview_audio":
            result = synthesize(store, job, provider_factory)
        elif job.kind == "interview_feedback":
            result = generate_feedback(store, job, provider_factory)
        elif job.kind == "answer_speech":
            result = transcribe_take(store, job, provider_factory)
        elif job.account != store.settings.azure_speech.account_ref:
            raise ProviderError("account_changed")
        else:
            client = provider_factory(store.settings)
            try:
                result = client.voice_catalog()
            finally:
                client.close()
    except BatchPending:
        store.defer_poll(job)
    except ProviderError as exc:
        store.finish(job, error=exc.code, retry=exc.retryable, retry_after=exc.retry_after)
    except OSError:
        store.finish(job, error="storage_unavailable", retry=True)
    except Exception:
        # Deletion can release the source while a parser is running outside its transaction.
        with store.transaction() as db:
            if db.execute("SELECT 1 FROM jobs WHERE id=? AND lease=?", (job.id,job.token)).fetchone():
                raise
    else:
        store.finish(job, result)


def work(settings, stop=None):
    store = Store(settings)
    store.migrate()
    if stop is None:
        stop = threading.Event()
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
    worker_id = uuid4().hex
    pending = {}
    next_heartbeat = 0
    try:
        with ThreadPoolExecutor(max_workers=settings.limits.worker_concurrency) as pool:
            while not stop.is_set() or pending:
                for future in list(pending):
                    if future.done():
                        future.result()
                        del pending[future]
                if time.monotonic() >= next_heartbeat:
                    store.heartbeat(worker_id, list(pending.values()))
                    next_heartbeat = time.monotonic() + LEASE_SECONDS / 4
                if not stop.is_set() and len(pending) < settings.limits.worker_concurrency:
                    job = store.claim()
                    if job:
                        pending[pool.submit(process, store, job)] = job
                        continue
                time.sleep(0.25)
    finally:
        store.remove_worker(worker_id)
