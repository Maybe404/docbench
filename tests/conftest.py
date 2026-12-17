"""All integration tests run against a disposable store and loopback fakes."""

import shutil

import pytest

from lab import config, core, jobs, service


@pytest.fixture()
def home(tmp_path, monkeypatch):
    data = tmp_path / "datasets"
    shutil.copytree(core.ROOT / "datasets/starter", data / "starter")
    conf = tmp_path / "engines.toml"
    shutil.copyfile(core.ROOT / "config/engines.toml", conf)
    monkeypatch.setattr(config, "CONF", conf)
    for m in [core, jobs, service]:
        for attr, val in [("DATA", data), ("RUNS", tmp_path / "runs"), ("HOME", tmp_path)]:
            if hasattr(m, attr):
                monkeypatch.setattr(m, attr, val)
    monkeypatch.setenv("DOCBENCH_HOME", str(tmp_path))
    service._cached.cache_clear()
    service._results.cache_clear()
    return tmp_path
