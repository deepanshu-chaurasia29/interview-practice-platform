"""Remove owned resources and their worker data in one SQLite transaction."""
import time


def purge(db, workspace, *, resume=None, interview=None):
    # Temporary sets keep joins stable even after parent rows are removed.
    for name in ("versions","sessions","tasks"):
        db.execute(f"CREATE TEMP TABLE IF NOT EXISTS {name}(id TEXT PRIMARY KEY)")
        db.execute(f"DELETE FROM {name}")
    if resume:
        db.execute("""WITH RECURSIVE ancestors(id,parent_id) AS (
            SELECT id,parent_id FROM resumes WHERE id=? AND workspace=?
            UNION SELECT r.id,r.parent_id FROM resumes r JOIN ancestors a ON r.id=a.parent_id WHERE r.workspace=?),
            family(id) AS (SELECT id FROM ancestors WHERE parent_id IS NULL UNION
            SELECT r.id FROM resumes r JOIN family f ON r.parent_id=f.id WHERE r.workspace=?)
            INSERT INTO versions SELECT id FROM family""",(resume,workspace,workspace,workspace))
    elif not interview:
        db.execute("INSERT INTO versions SELECT id FROM resumes WHERE workspace=?",(workspace,))
    db.execute("INSERT INTO sessions SELECT id FROM interviews WHERE resume_id IN versions")
    if interview:
        db.execute("""INSERT INTO sessions SELECT i.id FROM interviews i JOIN resumes r ON r.id=i.resume_id
            WHERE i.id=? AND r.workspace=?""",(interview,workspace))
    if (resume and not db.execute("SELECT 1 FROM versions").fetchone()) or (
            interview and not db.execute("SELECT 1 FROM sessions").fetchone()):
        return None
    db.execute("""INSERT INTO tasks SELECT job_id FROM resumes WHERE id IN versions
        UNION SELECT job_id FROM reviews WHERE resume_id IN versions
        UNION SELECT job_id FROM interviews WHERE id IN sessions
        UNION SELECT job_id FROM reports WHERE interview_id IN sessions
        UNION SELECT a.id FROM takes a JOIN interview_turns t ON t.id=a.question_id WHERE t.interview_id IN sessions""")
    if not interview and not resume:
        db.execute("INSERT INTO tasks SELECT job_id FROM interview_audio WHERE workspace=?", (workspace,))
    else:
        # Keep a shared rendition while another interview in this workspace still references it.
        db.execute("""INSERT INTO tasks SELECT a.job_id FROM interview_audio a WHERE a.workspace=?
            AND EXISTS(SELECT 1 FROM interview_turns t JOIN interviews i ON t.interview_id=i.id
                       WHERE i.id IN sessions AND i.voice_signature=a.signature AND json_extract(t.prompt,'$.question')=a.phrase)
            AND NOT EXISTS(SELECT 1 FROM interview_turns t JOIN interviews i ON t.interview_id=i.id
                       JOIN resumes r ON i.resume_id=r.id WHERE i.id NOT IN sessions AND r.workspace=?
                       AND i.voice_signature=a.signature AND json_extract(t.prompt,'$.question')=a.phrase)""",(workspace,workspace))
    removed = [r[0] for r in db.execute("SELECT id FROM versions")]
    db.execute("""DELETE FROM review_requests WHERE workspace=? AND (json_extract(ticket,'$.job_id') IN tasks
                  OR json_extract(ticket,'$.id') IN sessions)""",(workspace,))
    db.execute("DELETE FROM scan_steps WHERE job_id IN tasks")
    db.execute("DELETE FROM applied_drafts WHERE resume_id IN versions")
    db.execute("UPDATE interview_turns SET take_id=NULL WHERE interview_id IN sessions")
    db.execute("DELETE FROM takes WHERE id IN tasks")
    db.execute("DELETE FROM reports WHERE interview_id IN sessions")
    db.execute("DELETE FROM interview_turns WHERE interview_id IN sessions")
    db.execute("DELETE FROM interviews WHERE id IN sessions")
    db.execute("DELETE FROM interview_audio WHERE job_id IN tasks")
    db.execute("DELETE FROM reviews WHERE resume_id IN versions")
    db.execute("DELETE FROM resumes WHERE id IN versions")
    db.execute("DELETE FROM jobs WHERE id IN tasks")
    return removed


def expire_workspaces(db):
    for row in db.execute("SELECT token_hash FROM workspaces WHERE expires<=?",(time.time(),)).fetchall():
        workspace = row[0]
        purge(db,workspace)
        db.execute("DELETE FROM review_requests WHERE workspace=?",(workspace,))
        db.execute("DELETE FROM workspaces WHERE token_hash=?",(workspace,))
