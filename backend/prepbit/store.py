import json
import sqlite3
import time
import tempfile
from contextlib import closing, contextmanager
from dataclasses import dataclass
from uuid import uuid4

from .settings import Settings
from .retention import expire_workspaces

LEASE_SECONDS = 30


@dataclass(frozen=True)
class Job:
    id: str
    kind: str
    token: str
    account: str


class Store:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.path = settings.storage.sqlite_path

    @contextmanager
    def transaction(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    def migrate(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.settings.storage.assets_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=self.settings.storage.assets_dir):
            pass
        with self.transaction() as db:
            db.execute("PRAGMA journal_mode=WAL")
        with self.transaction(write=True) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 6:
                raise RuntimeError("Unsupported database schema")
            if version == 0:
                db.execute("""CREATE TABLE jobs (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, account TEXT NOT NULL,
                    state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                    lease TEXT, expires REAL, available REAL NOT NULL, result TEXT, error TEXT)""")
                db.execute("CREATE INDEX jobs_ready ON jobs(state, available)")
                db.execute("CREATE TABLE workers (id TEXT PRIMARY KEY, seen REAL NOT NULL)")
                db.execute("PRAGMA user_version=1")
            if version < 2:
                db.execute("""CREATE TABLE workspaces(
                    token_hash TEXT PRIMARY KEY, expires REAL NOT NULL)""")
                db.execute("""CREATE TABLE resumes(
                    id TEXT PRIMARY KEY, workspace TEXT NOT NULL REFERENCES workspaces(token_hash),
                    parent_id TEXT REFERENCES resumes(id), job_id TEXT UNIQUE NOT NULL REFERENCES jobs(id),
                    name TEXT NOT NULL, kind TEXT NOT NULL, size INTEGER NOT NULL, source BLOB,
                    request_key TEXT NOT NULL, digest TEXT NOT NULL, created REAL NOT NULL,
                    mode TEXT NOT NULL, stage TEXT NOT NULL, UNIQUE(workspace, request_key))""")
                db.execute("""CREATE TABLE scan_steps(job_id TEXT NOT NULL REFERENCES jobs(id),
                    step TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(job_id,step))""")
                db.execute("PRAGMA user_version=2")
            if version < 3:
                db.execute("""CREATE TABLE reviews(
                    id TEXT PRIMARY KEY, resume_id TEXT NOT NULL REFERENCES resumes(id),
                    job_id TEXT UNIQUE NOT NULL REFERENCES jobs(id), options TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 0, decisions TEXT NOT NULL DEFAULT '{}')""")
                db.execute("CREATE INDEX reviews_by_resume ON reviews(resume_id,options)")
                db.execute("""CREATE TABLE review_requests(
                    workspace TEXT NOT NULL REFERENCES workspaces(token_hash), key TEXT NOT NULL,
                    digest TEXT NOT NULL, ticket TEXT NOT NULL, PRIMARY KEY(workspace,key))""")
                db.execute("""CREATE TABLE applied_drafts(
                    review_id TEXT NOT NULL REFERENCES reviews(id), revision INTEGER NOT NULL,
                    resume_id TEXT NOT NULL REFERENCES resumes(id), PRIMARY KEY(review_id, revision))""")
                db.execute("PRAGMA user_version=3")
            if version < 4:
                db.execute("""CREATE TABLE interviews(
                    id TEXT PRIMARY KEY, resume_id TEXT NOT NULL REFERENCES resumes(id),
                    job_id TEXT UNIQUE NOT NULL REFERENCES jobs(id), role TEXT NOT NULL,
                    voice TEXT NOT NULL, voice_signature TEXT NOT NULL, count INTEGER NOT NULL,
                    started REAL, finished REAL)""")
                db.execute("""CREATE TABLE interview_turns(
                    id TEXT PRIMARY KEY, interview_id TEXT NOT NULL REFERENCES interviews(id),
                    ordinal INTEGER NOT NULL, prompt TEXT NOT NULL, answer TEXT, answered REAL,
                    UNIQUE(interview_id,ordinal))""")
                db.execute("""CREATE TABLE interview_audio(
                    job_id TEXT PRIMARY KEY REFERENCES jobs(id), workspace TEXT NOT NULL REFERENCES workspaces(token_hash),
                    signature TEXT NOT NULL, voice TEXT NOT NULL, phrase TEXT NOT NULL, wav BLOB,
                    UNIQUE(workspace,signature,phrase))""")
                db.execute("PRAGMA user_version=4")
            if version < 5:
                db.execute("""CREATE TABLE takes(
                    id TEXT PRIMARY KEY REFERENCES jobs(id), question_id TEXT NOT NULL REFERENCES interview_turns(id),
                    created REAL NOT NULL, duration REAL NOT NULL, wav BLOB)""")
                db.execute("CREATE INDEX takes_by_question ON takes(question_id,created)")
                db.execute("ALTER TABLE interview_turns ADD COLUMN take_id TEXT REFERENCES takes(id)")
                db.execute("PRAGMA user_version=5")
            if version < 6:
                db.execute("""CREATE TABLE reports(
                    interview_id TEXT PRIMARY KEY REFERENCES interviews(id),
                    job_id TEXT UNIQUE NOT NULL REFERENCES jobs(id), model TEXT NOT NULL, digest TEXT NOT NULL)""")
                db.execute("PRAGMA user_version=6")

    def heartbeat(self, worker: str, jobs: list[Job]):
        now = time.time()
        with self.transaction(write=True) as db:
            expire_workspaces(db)
            db.execute("DELETE FROM workers WHERE seen < ?", (now - LEASE_SECONDS,))
            db.execute("INSERT OR REPLACE INTO workers VALUES (?,?)", (worker, now))
            for job in jobs:
                db.execute("""UPDATE jobs SET expires=? WHERE id=? AND state='running'
                              AND lease=? AND expires>?""", (now + LEASE_SECONDS, job.id, job.token, now))

    def remove_worker(self, worker: str):
        with self.transaction(write=True) as db:
            db.execute("DELETE FROM workers WHERE id=?", (worker,))

    def worker_ready(self):
        with self.transaction() as db:
            return bool(db.execute("SELECT 1 FROM workers WHERE seen>? LIMIT 1",
                                   (time.time() - LEASE_SECONDS,)).fetchone())

    def enqueue(self, kind: str, account: str = "") -> str:
        if kind not in ("storage_probe", "voice_catalog"):
            raise ValueError("Unknown job type")
        job_id = uuid4().hex
        with self.transaction(write=True) as db:
            db.execute("""INSERT INTO jobs(id,kind,account,state,available)
                          VALUES (?,?,?,'queued',?)""", (job_id, kind, account, time.time()))
        return job_id

    def claim(self) -> Job | None:
        now = time.time()
        limit = self.settings.limits.max_job_attempts
        with self.transaction(write=True) as db:
            db.execute("""UPDATE jobs SET state='failed', error='attempts_exhausted', lease=NULL,
                          expires=NULL WHERE state='running' AND expires<=? AND attempts>=?""", (now, limit))
            db.execute("""UPDATE jobs SET state='failed', error='input_expired', lease=NULL, expires=NULL
                          WHERE state IN ('queued','running') AND id IN
                          (SELECT job_id FROM resumes WHERE source IS NOT NULL AND created<?)""",
                       (now - self.settings.storage.retry_input_hours * 3600,))
            db.execute("""UPDATE resumes SET source=NULL WHERE source IS NOT NULL AND job_id IN
                          (SELECT id FROM jobs WHERE state='failed')""")
            db.execute("DELETE FROM scan_steps WHERE job_id IN (SELECT id FROM jobs WHERE state='failed' AND kind!='interview_feedback')")
            db.execute("""UPDATE jobs SET state='failed',error='input_expired',lease=NULL,expires=NULL
                WHERE state IN ('queued','running') AND id IN
                (SELECT id FROM takes WHERE wav IS NOT NULL AND created<?)""",
                (now - self.settings.storage.retry_input_hours * 3600,))
            db.execute("UPDATE takes SET wav=NULL WHERE wav IS NOT NULL AND id IN (SELECT id FROM jobs WHERE state='failed')")
            row = db.execute("""SELECT id, kind, account FROM jobs WHERE
                              (state='queued' AND available<=?) OR (state='running' AND expires<=?)
                              ORDER BY available, rowid LIMIT 1""", (now, now)).fetchone()
            if not row:
                return None
            job = Job(row["id"], row["kind"], uuid4().hex, row["account"])
            db.execute("""UPDATE jobs SET state='running', attempts=attempts+1, lease=?, expires=?
                          WHERE id=?""", (job.token, now + LEASE_SECONDS, job.id))
            return job

    def defer_poll(self, job):
        now = time.time()
        with self.transaction(write=True) as db:
            db.execute("""UPDATE jobs SET state='queued', available=?, attempts=attempts-1, lease=NULL, expires=NULL
                          WHERE id=? AND state='running' AND lease=? AND expires>?""", (now+2, job.id, job.token, now))

    def finish(self, job: Job, result=None, *, error=None, retry=False, retry_after=0):
        now = time.time()
        with self.transaction(write=True) as db:
            row = db.execute("""SELECT attempts FROM jobs WHERE id=? AND state='running'
                              AND lease=? AND expires>?""", (job.id, job.token, now)).fetchone()
            if row is None:
                return False
            requeue = retry and row["attempts"] < self.settings.limits.max_job_attempts
            state = "queued" if requeue else ("failed" if error else "succeeded")
            if job.kind == "interview_audio" and state == "succeeded":
                db.execute("UPDATE interview_audio SET wav=? WHERE job_id=?", (result, job.id))
                result = {"audio": "ready"}
            delay = max(retry_after, min(60, 2 ** min(row["attempts"], 6))) if requeue else 0
            db.execute("""UPDATE jobs SET state=?, result=?, error=?, available=?, lease=NULL,
                          expires=NULL WHERE id=?""",
                       (state, json.dumps(result), error, now + delay, job.id))
            if job.kind == "interview_feedback" and state == "succeeded":
                db.execute("DELETE FROM scan_steps WHERE job_id=?", (job.id,))
            if job.kind in ("resume_scan", "resume_review", "answer_speech") and state != "queued":
                if job.kind == "answer_speech":
                    db.execute("UPDATE takes SET wav=NULL WHERE id=?", (job.id,))
                if job.kind == "resume_scan":
                    db.execute("UPDATE resumes SET source=NULL WHERE job_id=?", (job.id,))
                db.execute("DELETE FROM scan_steps WHERE job_id=?", (job.id,))
            return True

    def status(self, job_id: str):
        with self.transaction() as db:
            row = db.execute("SELECT state,attempts,error,result FROM jobs WHERE id=?", (job_id,)).fetchone()
            return None if row is None else {**dict(row), "result": json.loads(row["result"] or "null")}
