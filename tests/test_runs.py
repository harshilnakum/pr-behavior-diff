import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from pr_behavior_diff.runs import (
    ACTION_DONE,
    ACTION_IN_PROGRESS,
    ACTION_RETRY,
    ACTION_START,
    COMPLETED,
    DIFFING,
    FALLBACK_WARN,
    INFRA_ERROR,
    INIT,
    INVESTIGATING,
    POLICY_GATE,
    PROVISIONING,
    PUBLISHING,
    REPLAYING,
    TRANSITIONS,
    RunError,
    RunStore,
)

REPO = "acme/orders"
SHA = "a1b2c3d4"


@pytest.fixture
def store(tmp_path):
    run_store = RunStore("sqlite:///" + str(tmp_path / "runs.db"))
    run_store.create_tables()
    yield run_store
    run_store.close()


def walk(store, run_id, states):
    for state in states:
        store.advance(run_id, state)


FULL_PATH = [
    PROVISIONING,
    REPLAYING,
    DIFFING,
    INVESTIGATING,
    POLICY_GATE,
    PUBLISHING,
]


def test_first_claim_starts_a_new_run(store):
    claim = store.claim(REPO, 7, SHA)
    assert claim.action == ACTION_START
    assert claim.run.state == INIT
    assert claim.run.attempts == 1
    assert claim.run.verdict is None
    assert claim.run.repo == REPO
    assert claim.run.pr_number == 7
    assert claim.run.head_sha == SHA


def test_second_claim_of_a_running_job_does_not_start_another(store):
    first = store.claim(REPO, 7, SHA)
    store.advance(first.run.run_id, PROVISIONING)
    second = store.claim(REPO, 7, SHA)
    assert second.action == ACTION_IN_PROGRESS
    assert second.run.run_id == first.run.run_id
    assert second.run.state == PROVISIONING


def test_claim_of_a_finished_run_returns_the_stored_verdict(store):
    run_id = store.claim(REPO, 7, SHA).run.run_id
    walk(store, run_id, FULL_PATH)
    store.finish(run_id, "FAIL")
    again = store.claim(REPO, 7, SHA)
    assert again.action == ACTION_DONE
    assert again.run.state == COMPLETED
    assert again.run.verdict == "FAIL"
    assert again.run.attempts == 1


def test_infra_error_can_be_retried_once_per_claim(store):
    run_id = store.claim(REPO, 7, SHA).run.run_id
    store.advance(run_id, PROVISIONING)
    store.fail_infra(run_id, "env_old failed its health check")
    assert store.get(run_id).error == "env_old failed its health check"
    retry = store.claim(REPO, 7, SHA)
    assert retry.action == ACTION_RETRY
    assert retry.run.run_id == run_id
    assert retry.run.state == INIT
    assert retry.run.attempts == 2
    assert retry.run.error is None
    again = store.claim(REPO, 7, SHA)
    assert again.action == ACTION_IN_PROGRESS
    assert again.run.attempts == 2


def test_only_one_of_two_racing_retries_wins(store):
    run_id = store.claim(REPO, 7, SHA).run.run_id
    store.fail_infra(run_id, "flake")
    assert store.reset_for_retry(run_id, "t1") is True
    assert store.reset_for_retry(run_id, "t2") is False
    assert store.get(run_id).attempts == 2


def test_a_run_that_is_not_in_infra_error_cannot_be_reset(store):
    run_id = store.claim(REPO, 7, SHA).run.run_id
    store.advance(run_id, PROVISIONING)
    assert store.reset_for_retry(run_id, "t") is False
    run = store.get(run_id)
    assert run.state == PROVISIONING
    assert run.attempts == 1


def test_retry_clears_the_old_attempts_artifacts(store):
    run_id = store.claim(REPO, 7, SHA).run.run_id
    store.save_artifact(run_id, "report_json", "{}")
    store.fail_infra(run_id, "boom")
    store.claim(REPO, 7, SHA)
    assert store.list_artifacts(run_id) == []


def test_different_sha_or_pr_or_repo_is_a_different_run(store):
    first = store.claim(REPO, 7, SHA)
    others = [
        store.claim(REPO, 7, "other"),
        store.claim(REPO, 8, SHA),
        store.claim("acme/other", 7, SHA),
    ]
    ids = {first.run.run_id}
    for claim in others:
        assert claim.action == ACTION_START
        ids.add(claim.run.run_id)
    assert len(ids) == 4


def test_many_threads_claiming_one_key_start_exactly_one_run(tmp_path):
    url = "sqlite:///" + str(tmp_path / "race.db")
    first = RunStore(url)
    first.create_tables()

    def claim_once(_):
        local = RunStore(url)
        try:
            return local.claim(REPO, 9, SHA).action
        finally:
            local.close()

    with ThreadPoolExecutor(max_workers=8) as pool:
        actions = list(pool.map(claim_once, range(16)))
    first.close()
    assert actions.count(ACTION_START) == 1
    assert actions.count(ACTION_IN_PROGRESS) == 15


def test_full_path_without_agent_for_a_clean_run(store):
    run_id = store.claim(REPO, 7, SHA).run.run_id
    walk(store, run_id, [PROVISIONING, REPLAYING, DIFFING, PUBLISHING])
    finished = store.finish(run_id, "PASS")
    assert finished.state == COMPLETED
    assert finished.verdict == "PASS"


def test_fallback_warn_path(store):
    run_id = store.claim(REPO, 7, SHA).run.run_id
    walk(store, run_id, [PROVISIONING, REPLAYING, DIFFING, INVESTIGATING])
    walk(store, run_id, [FALLBACK_WARN, PUBLISHING])
    assert store.finish(run_id, "WARN").verdict == "WARN"


def test_cannot_skip_a_state(store):
    run_id = store.claim(REPO, 7, SHA).run.run_id
    with pytest.raises(RunError, match="INIT cannot move to REPLAYING"):
        store.advance(run_id, REPLAYING)
    assert store.get(run_id).state == INIT


def test_cannot_go_backwards_or_leave_a_finished_run(store):
    run_id = store.claim(REPO, 7, SHA).run.run_id
    walk(store, run_id, [PROVISIONING, REPLAYING])
    with pytest.raises(RunError):
        store.advance(run_id, PROVISIONING)
    walk(store, run_id, [DIFFING, PUBLISHING])
    store.finish(run_id, "PASS")
    with pytest.raises(RunError):
        store.advance(run_id, INIT)
    with pytest.raises(RunError):
        store.fail_infra(run_id, "late")


def test_finish_needs_publishing_and_a_known_verdict(store):
    run_id = store.claim(REPO, 7, SHA).run.run_id
    with pytest.raises(RunError, match="cannot be completed"):
        store.finish(run_id, "PASS")
    walk(store, run_id, [PROVISIONING, REPLAYING, DIFFING, PUBLISHING])
    with pytest.raises(RunError, match="unknown verdict"):
        store.finish(run_id, "MAYBE")


def test_every_working_state_can_end_in_infra_error():
    for state, targets in TRANSITIONS.items():
        if state in (COMPLETED, INFRA_ERROR):
            assert targets == ()
        else:
            assert INFRA_ERROR in targets


def test_moving_a_run_that_changed_underneath_is_refused(store):
    run_id = store.claim(REPO, 7, SHA).run.run_id
    stale = store.get(run_id)
    store.advance(run_id, PROVISIONING)
    with pytest.raises(RunError, match="changed while moving"):
        store.swap_state(stale, PROVISIONING, "now")


def test_unknown_run_is_an_error(store):
    with pytest.raises(RunError, match="no run 99"):
        store.get(99)


@pytest.mark.parametrize(
    "args",
    [
        ("", 1, SHA),
        (REPO, 0, SHA),
        (REPO, -3, SHA),
        (REPO, "7", SHA),
        (REPO, 1, ""),
        (None, 1, SHA),
    ],
)
def test_bad_keys_are_rejected(store, args):
    with pytest.raises(RunError):
        store.claim(*args)


def test_times_are_stored_and_updated(store):
    run_id = store.claim(REPO, 7, SHA, now="2026-12-21T10:00:00").run.run_id
    store.advance(run_id, PROVISIONING, now="2026-12-21T10:00:05")
    run = store.get(run_id)
    assert run.created_at == "2026-12-21T10:00:00"
    assert run.updated_at == "2026-12-21T10:00:05"


def test_artifacts_are_saved_replaced_and_listed(store):
    run_id = store.claim(REPO, 7, SHA).run.run_id
    store.save_artifact(run_id, "report_md", "# first")
    store.save_artifact(run_id, "report_json", "{}")
    store.save_artifact(run_id, "report_md", "# second")
    assert store.get_artifact(run_id, "report_md") == "# second"
    assert store.list_artifacts(run_id) == ["report_json", "report_md"]
    assert store.get_artifact(run_id, "missing") is None


def test_artifact_for_an_unknown_run_is_refused(store):
    with pytest.raises(RunError):
        store.save_artifact(42, "report_md", "x")


def test_data_survives_a_new_store_on_the_same_database(tmp_path):
    url = "sqlite:///" + str(tmp_path / "keep.db")
    one = RunStore(url)
    one.create_tables()
    run_id = one.claim(REPO, 7, SHA).run.run_id
    one.close()
    two = RunStore(url)
    two.create_tables()
    assert two.get(run_id).state == INIT
    assert two.claim(REPO, 7, SHA).action == ACTION_IN_PROGRESS
    two.close()


@pytest.mark.skipif(
    "TEST_DATABASE_URL" not in os.environ,
    reason="needs TEST_DATABASE_URL",
)
def test_same_flow_on_postgres():
    url = os.environ["TEST_DATABASE_URL"].replace(
        "postgresql://", "postgresql+psycopg://"
    )
    run_store = RunStore(url)
    with run_store.engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS run_artifacts"))
        conn.execute(text("DROP TABLE IF EXISTS runs"))
    run_store.create_tables()
    first = run_store.claim(REPO, 7, SHA)
    second = run_store.claim(REPO, 7, SHA)
    assert first.action == ACTION_START
    assert second.action == ACTION_IN_PROGRESS
    run_store.fail_infra(first.run.run_id, "flake")
    assert run_store.claim(REPO, 7, SHA).action == ACTION_RETRY
    run_store.save_artifact(first.run.run_id, "k", "v")
    assert run_store.get_artifact(first.run.run_id, "k") == "v"
    with run_store.engine.begin() as conn:
        conn.execute(text("DROP TABLE run_artifacts"))
        conn.execute(text("DROP TABLE runs"))
    run_store.close()
