"""A big change is checked in shards, and a review that needs many agent runs asks before it starts."""
import json
import os

import cursor_review as cr
import pr_reviewer as m
import routing
from conftest import key, load, make_pr


def entry(path, lines=10, kind="source"):
    return {"path": path, "kind": kind, "additions": lines, "deletions": 0}


def test_a_small_change_is_one_shard():
    assert routing.shards([entry("a.py"), entry("b.py")]) == [["a.py", "b.py"]]


def test_files_outside_every_check_are_in_no_shard():
    entries = [entry("a.py"), entry("pnpm-lock.yaml", 9000, "lock-or-generated"), entry("x.png", 1, "asset")]
    assert routing.shards(entries) == [["a.py"]]
    assert routing.shards([entry("x.png", 1, "asset")]) == []


def test_a_shard_has_at_most_so_many_files_and_lines_and_keeps_folders_together():
    entries = [entry(f"src/{n:02d}.py") for n in range(7)] + [entry("zeta/a.py")]
    found = routing.shards(entries, max_files=3, max_lines=1000)
    assert [len(s) for s in found] == [3, 3, 2] and found[-1] == ["src/06.py", "zeta/a.py"]
    by_lines = routing.shards([entry("a", 600), entry("b", 600), entry("c", 600)], max_files=25, max_lines=1500)
    assert by_lines == [["a", "b"], ["c"]]


def test_one_file_over_the_line_limit_is_a_shard_of_its_own():
    assert routing.shards([entry("a", 10), entry("big", 5000), entry("c", 10)], max_lines=1500) == [
        ["a"], ["big"], ["c"]]


def test_each_check_runs_once_per_shard_but_the_follow_up_and_verification_once():
    agents = list(cr.SUBAGENTS)
    assert routing.launches(agents, 1) == len(agents) == 8
    assert routing.launches(agents, 3) == 6 * 3 + 2
    assert routing.launches(["prr-docs", "prr-verify"], 0) == 2


def test_shards_are_written_for_the_agents(tmp_path):
    routing.write_shards(str(tmp_path), [["a.py", "b.py"], ["c.py"]])
    assert (tmp_path / "context" / "shards" / "1.txt").read_text() == "a.py\nb.py\n"
    assert json.loads((tmp_path / "context" / "shards.json").read_text()) == [
        {"shard": 1, "files": ["a.py", "b.py"]}, {"shard": 2, "files": ["c.py"]}]


def test_the_prompt_tells_the_orchestrator_about_shards_only_for_a_big_change():
    small = cr.review_prompt("acme/web#1", "origin/main")
    big = cr.review_prompt("acme/web#1", "origin/main", shards=3)
    assert "shard" not in small and "<!--" not in small
    assert "split into 3 shards" in big and "Your shard is the files listed in" in big
    assert "<!--" not in big and "{{" not in big
    assert len(big.splitlines()) > len(small.splitlines())


def test_the_defaults_and_bad_limits(config_path):
    config = m.load_config()
    assert (config["shard_files"], config["shard_lines"], config["confirm_launches"]) == (25, 1500, 12)
    config_path.write_text(json.dumps({"repos": [], "shard_files": 10, "shard_lines": -1, "confirm_launches": "x"}))
    config = m.load_config()
    assert (config["shard_files"], config["shard_lines"], config["confirm_launches"]) == (10, 1500, 12)


BIG = [entry(f"src/f{n:03d}.py") for n in range(60)]


def start(app, monkeypatch, manifest, auto=False, **config):
    started, launched, alerts = [], [], []
    monkeypatch.setattr(m.cursor_review, "prepare", lambda *a: {"base": "main", "head": "h", "manifest": manifest})
    monkeypatch.setattr(m.cursor_review, "start", lambda *a, **kw: started.append(kw) or None)
    monkeypatch.setattr(app, "_review_started", lambda key, session, proc, meta: launched.append(meta))
    monkeypatch.setattr(m.rumps, "alert", lambda *a, **kw: alerts.append(a) or alerts_answer[0])
    alerts_answer = [1]
    app.config.update(config)
    load(app, make_pr(1))
    app._start_review(key(1), auto=auto)
    return started, launched, alerts, alerts_answer


def test_a_small_review_starts_at_once(app, monkeypatch):
    started, launched, alerts, _ = start(app, monkeypatch, [entry("a.py")])
    assert len(started) == 1 and "shards" not in started[0] and alerts == [] and launched


def test_a_big_review_asks_first_and_runs_in_shards(app, monkeypatch):
    started, launched, alerts, _ = start(app, monkeypatch, BIG)
    assert len(alerts) == 1 and alerts[0][0] == "Review a big PR?"
    assert "60 files" in alerts[0][1] and "3 shards" in alerts[0][1] and "about 19 agent runs" in alerts[0][1] and "about 7 for a small PR" in alerts[0][1]
    assert started[0]["shards"] == 3 and launched
    assert os.path.isfile(os.path.join(m.review_dir(key(1)), "context", "shards", "3.txt"))


def test_cancelling_the_question_drops_the_review(app, monkeypatch):
    started, launched = [], []
    monkeypatch.setattr(m.cursor_review, "prepare", lambda *a: {"base": "main", "head": "h", "manifest": BIG})
    monkeypatch.setattr(m.cursor_review, "start", lambda *a, **kw: started.append(kw))
    monkeypatch.setattr(app, "_review_started", lambda *a: launched.append(a))
    monkeypatch.setattr(m.rumps, "alert", lambda *a, **kw: 0)
    load(app, make_pr(1))
    app._start_review(key(1))
    assert started == [] and launched == [] and key(1) not in app.state["reviews"]


def test_an_automatic_review_of_a_big_pr_doesnt_start_and_says_why(app, monkeypatch, notes):
    started, launched, alerts, _ = start(app, monkeypatch, BIG, auto=True)
    assert started == [] and alerts == []
    job = app.state["reviews"][key(1)]
    assert job["status"] == "failed" and job["error"].startswith("Too big for an automatic review")
    assert any("failed" in n for n in notes)


def test_the_limit_can_be_raised(app, monkeypatch):
    started, launched, alerts, _ = start(app, monkeypatch, BIG, confirm_launches=100)
    assert alerts == [] and started[0]["shards"] == 3
