"""Every language repository through the same setup as scripts/run_languages.sh (manual engine, lean2), on the mock
model: the run completes, the agents end with no stale names, and the repository still passes its own tests."""
import json

import pytest

from ctxdrift.repository.taskspec import available, load_task
from ctxdrift.run_experiment import main, run_tests


@pytest.mark.parametrize("lang", available())
def test_full_lean2_run_per_language(lang, tmp_path):
    main(["--task", lang, "--engine", "manual", "--modes", "lean2", "--lockstep", "--backend", "mock",
          "--runs", "1", "--scenarios", "moderate,heavy,churn", "--out", str(tmp_path)])
    out = json.loads(next(tmp_path.iterdir()).joinpath("results.json").read_text())
    rows = out["rows"]
    assert rows and {r["scenario"] for r in rows} == {"moderate", "heavy", "churn"}
    assert all(r["mode"] == "lean2" for r in rows)
    lead = [r for r in rows if r["role"] == "lead"]
    assert len(lead) == 3 and all(not r["stale_mentions"] for r in lead), lang
    task = load_task(lang)
    assert run_tests(task.seed(), task)[0] in (True, None), lang
