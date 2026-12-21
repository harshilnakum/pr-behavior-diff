from pathlib import Path

import yaml

ROOT = Path(__file__).parent.parent


def load_compose():
    text = (ROOT / "docker-compose.yml").read_text()
    return yaml.safe_load(text)


def test_has_two_services_and_two_databases():
    services = load_compose()["services"]
    names = set(services)
    assert names == {"db_old", "db_new", "env_old", "env_new"}


def test_each_environment_has_its_own_database():
    services = load_compose()["services"]
    old_url = services["env_old"]["environment"]["DATABASE_URL"]
    new_url = services["env_new"]["environment"]["DATABASE_URL"]
    assert "@db_old:" in old_url
    assert "@db_new:" in new_url
    assert old_url != new_url


def test_both_databases_load_the_same_seed():
    services = load_compose()["services"]
    old_volumes = services["db_old"]["volumes"]
    new_volumes = services["db_new"]["volumes"]
    assert old_volumes == new_volumes
    assert old_volumes[0].startswith("./env/seed.sql:")
    assert (ROOT / "env" / "seed.sql").exists()


def test_environments_use_different_host_ports():
    services = load_compose()["services"]
    old_ports = services["env_old"]["ports"]
    new_ports = services["env_new"]["ports"]
    assert old_ports == ["8001:8000"]
    assert new_ports == ["8002:8000"]


def test_services_wait_for_a_healthy_database():
    services = load_compose()["services"]
    for name, db in [("env_old", "db_old"), ("env_new", "db_new")]:
        depends = services[name]["depends_on"]
        assert depends[db]["condition"] == "service_healthy"


def test_every_service_has_a_healthcheck():
    services = load_compose()["services"]
    for name, service in services.items():
        assert "healthcheck" in service, name


def test_build_sources_can_be_overridden():
    services = load_compose()["services"]
    old_context = services["env_old"]["build"]["context"]
    new_context = services["env_new"]["build"]["context"]
    assert old_context == "${OLD_SRC:-.}"
    assert new_context == "${NEW_SRC:-.}"


def test_database_ports_are_exposed_for_the_report_step():
    services = load_compose()["services"]
    assert services["db_old"]["ports"] == ["5441:5432"]
    assert services["db_new"]["ports"] == ["5442:5432"]


def test_ci_report_step_uses_both_database_ports():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "localhost:5441/orders" in text
    assert "localhost:5442/orders" in text
    assert "PASSED_NO_DIFF" in text
