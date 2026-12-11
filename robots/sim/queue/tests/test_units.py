"""Pure helpers: the memory reading, the run ID in a job log, the evaluation gate, CLI parsing."""
from simq.activities import JOB_LINE, judge, mem_available_gib, run_id_from_log
from simq.cli import parse


def test_mem_available(tmp_path):
    p = tmp_path / "meminfo"
    p.write_text("MemTotal:       127000000 kB\nMemFree:  1 kB\nMemAvailable:   28311552 kB\n")
    assert round(mem_available_gib(str(p)), 2) == 27.0


def test_run_id_is_the_last_one():
    log = "mlflow: run " + "a" * 32 + " in experiment 3\n...\nmlflow: run " + "b" * 32 + " in experiment 3\n"
    assert run_id_from_log(log) == "b" * 32
    assert run_id_from_log("no tracking") is None


def test_measure_first_line():
    m = JOB_LINE.match("job sim-mujoco-1795990000, log /srv/simq/logs/sim-mujoco-1795990000.log, samples /x.csv")
    assert m and m.group(1) == "sim-mujoco-1795990000" and m.group(2).endswith(".log")


def test_gate():
    assert judge("eval/episode_reward", 12.0, None).passed
    assert judge("eval/episode_reward", 12.0, 10).passed
    assert not judge("eval/episode_reward", 9.5, 10).passed
    missing = judge("final/mean_reward", None, 1)
    assert not missing.passed and "no final/mean_reward" in missing.reason


def test_cli_submit_passes_service_args():
    a = parse(["submit", "mujoco", "--min-reward", "10", "--register", "go1", "--", "--env", "Go1JoystickFlatTerrain"])
    assert (a.service, a.min_reward, a.register_as) == ("mujoco", 10.0, "go1")
    assert a.args == ["--env", "Go1JoystickFlatTerrain"]
    assert parse(["submit", "isaaclab"]).args == []
