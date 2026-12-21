from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    delete,
    insert,
    select,
    update,
)
from sqlalchemy.exc import IntegrityError

INIT = "INIT"
PROVISIONING = "PROVISIONING"
REPLAYING = "REPLAYING"
DIFFING = "DIFFING"
INVESTIGATING = "INVESTIGATING"
POLICY_GATE = "POLICY_GATE"
FALLBACK_WARN = "FALLBACK_WARN"
PUBLISHING = "PUBLISHING"
COMPLETED = "COMPLETED"
INFRA_ERROR = "INFRA_ERROR"

ACTION_START = "START"
ACTION_RETRY = "RETRY"
ACTION_IN_PROGRESS = "IN_PROGRESS"
ACTION_DONE = "DONE"

VERDICTS = ("PASS", "WARN", "FAIL")

TRANSITIONS = {
    INIT: (PROVISIONING, INFRA_ERROR),
    PROVISIONING: (REPLAYING, INFRA_ERROR),
    REPLAYING: (DIFFING, INFRA_ERROR),
    DIFFING: (INVESTIGATING, PUBLISHING, INFRA_ERROR),
    INVESTIGATING: (POLICY_GATE, FALLBACK_WARN, INFRA_ERROR),
    POLICY_GATE: (PUBLISHING, FALLBACK_WARN, INFRA_ERROR),
    FALLBACK_WARN: (PUBLISHING, INFRA_ERROR),
    PUBLISHING: (COMPLETED, INFRA_ERROR),
    COMPLETED: (),
    INFRA_ERROR: (),
}

metadata = MetaData()

runs_table = Table(
    "runs",
    metadata,
    Column("run_id", Integer, primary_key=True, autoincrement=True),
    Column("repo", String(200), nullable=False),
    Column("pr_number", Integer, nullable=False),
    Column("head_sha", String(64), nullable=False),
    Column("state", String(32), nullable=False),
    Column("verdict", String(16)),
    Column("attempts", Integer, nullable=False),
    Column("error", Text),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40), nullable=False),
    UniqueConstraint("repo", "pr_number", "head_sha", name="runs_key"),
)

artifacts_table = Table(
    "run_artifacts",
    metadata,
    Column("artifact_id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", Integer, ForeignKey("runs.run_id"), nullable=False),
    Column("kind", String(64), nullable=False),
    Column("content", Text, nullable=False),
    Column("created_at", String(40), nullable=False),
    UniqueConstraint("run_id", "kind", name="run_artifacts_kind"),
)


class RunError(ValueError):
    pass


@dataclass
class Run:
    run_id: int
    repo: str
    pr_number: int
    head_sha: str
    state: str
    verdict: str | None
    attempts: int
    error: str | None
    created_at: str
    updated_at: str


@dataclass
class Claim:
    run: Run
    action: str


class RunStore:
    def __init__(self, url):
        self.engine = create_engine(url)

    def create_tables(self):
        metadata.create_all(self.engine)

    def close(self):
        self.engine.dispose()

    def claim(self, repo, pr_number, head_sha, now=None):
        check_key(repo, pr_number, head_sha)
        stamp = now or utc_now()
        try:
            with self.engine.begin() as conn:
                result = conn.execute(
                    insert(runs_table).values(
                        repo=repo,
                        pr_number=pr_number,
                        head_sha=head_sha,
                        state=INIT,
                        attempts=1,
                        created_at=stamp,
                        updated_at=stamp,
                    )
                )
                run_id = result.inserted_primary_key[0]
            return Claim(self.get(run_id), ACTION_START)
        except IntegrityError:
            pass
        existing = self.find(repo, pr_number, head_sha)
        if existing.state == COMPLETED:
            return Claim(existing, ACTION_DONE)
        if existing.state == INFRA_ERROR:
            if self.reset_for_retry(existing.run_id, stamp):
                return Claim(self.get(existing.run_id), ACTION_RETRY)
            existing = self.get(existing.run_id)
        return Claim(existing, ACTION_IN_PROGRESS)

    def reset_for_retry(self, run_id, stamp):
        with self.engine.begin() as conn:
            result = conn.execute(
                update(runs_table)
                .where(runs_table.c.run_id == run_id)
                .where(runs_table.c.state == INFRA_ERROR)
                .values(
                    state=INIT,
                    attempts=runs_table.c.attempts + 1,
                    error=None,
                    updated_at=stamp,
                )
            )
            if result.rowcount != 1:
                return False
            conn.execute(
                delete(artifacts_table).where(artifacts_table.c.run_id == run_id)
            )
        return True

    def advance(self, run_id, new_state, now=None):
        run = self.get(run_id)
        if new_state not in TRANSITIONS.get(run.state, ()):
            raise RunError(run.state + " cannot move to " + new_state)
        self.swap_state(run, new_state, now or utc_now())
        return self.get(run_id)

    def finish(self, run_id, verdict, now=None):
        if verdict not in VERDICTS:
            raise RunError("unknown verdict: " + str(verdict))
        run = self.get(run_id)
        if COMPLETED not in TRANSITIONS.get(run.state, ()):
            raise RunError(run.state + " cannot be completed")
        self.swap_state(run, COMPLETED, now or utc_now(), verdict=verdict)
        return self.get(run_id)

    def fail_infra(self, run_id, error, now=None):
        run = self.get(run_id)
        if INFRA_ERROR not in TRANSITIONS.get(run.state, ()):
            raise RunError(run.state + " cannot fail")
        self.swap_state(run, INFRA_ERROR, now or utc_now(), error=error)
        return self.get(run_id)

    def swap_state(self, run, new_state, stamp, **extra):
        values = {"state": new_state, "updated_at": stamp}
        values.update(extra)
        with self.engine.begin() as conn:
            result = conn.execute(
                update(runs_table)
                .where(runs_table.c.run_id == run.run_id)
                .where(runs_table.c.state == run.state)
                .values(**values)
            )
        if result.rowcount != 1:
            raise RunError("run " + str(run.run_id) + " changed while moving")

    def get(self, run_id):
        with self.engine.connect() as conn:
            row = conn.execute(
                select(runs_table).where(runs_table.c.run_id == run_id)
            ).first()
        if row is None:
            raise RunError("no run " + str(run_id))
        return to_run(row)

    def find(self, repo, pr_number, head_sha):
        with self.engine.connect() as conn:
            row = conn.execute(
                select(runs_table)
                .where(runs_table.c.repo == repo)
                .where(runs_table.c.pr_number == pr_number)
                .where(runs_table.c.head_sha == head_sha)
            ).first()
        if row is None:
            return None
        return to_run(row)

    def save_artifact(self, run_id, kind, content, now=None):
        self.get(run_id)
        with self.engine.begin() as conn:
            conn.execute(
                delete(artifacts_table)
                .where(artifacts_table.c.run_id == run_id)
                .where(artifacts_table.c.kind == kind)
            )
            conn.execute(
                insert(artifacts_table).values(
                    run_id=run_id,
                    kind=kind,
                    content=content,
                    created_at=now or utc_now(),
                )
            )

    def get_artifact(self, run_id, kind):
        with self.engine.connect() as conn:
            row = conn.execute(
                select(artifacts_table.c.content)
                .where(artifacts_table.c.run_id == run_id)
                .where(artifacts_table.c.kind == kind)
            ).first()
        if row is None:
            return None
        return row[0]

    def list_artifacts(self, run_id):
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(artifacts_table.c.kind)
                .where(artifacts_table.c.run_id == run_id)
                .order_by(artifacts_table.c.kind)
            ).all()
        kinds = []
        for row in rows:
            kinds.append(row[0])
        return kinds


def check_key(repo, pr_number, head_sha):
    if not isinstance(repo, str) or repo.strip() == "":
        raise RunError("repo is empty")
    if not isinstance(pr_number, int) or pr_number < 1:
        raise RunError("pr_number must be a positive integer")
    if not isinstance(head_sha, str) or head_sha.strip() == "":
        raise RunError("head_sha is empty")


def to_run(row):
    return Run(
        run_id=row.run_id,
        repo=row.repo,
        pr_number=row.pr_number,
        head_sha=row.head_sha,
        state=row.state,
        verdict=row.verdict,
        attempts=row.attempts,
        error=row.error,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def utc_now():
    return datetime.now(UTC).isoformat()
