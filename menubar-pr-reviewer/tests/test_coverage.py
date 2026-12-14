"""The coverage report: what each check covered and left out, kept with the review."""
import json

import cursor_review as cr
from conftest import finish_review

REPORT = [
    {"check": "code", "runs": 2, "checked": 12,
     "skipped": [{"path": "pnpm-lock.yaml", "reason": "A lock file."}], "notes": "Read the callers too."},
    {"check": "tests", "runs": 1, "checked": 3, "skipped": [], "notes": ""},
]


def test_coverage_is_read_tolerantly():
    found = cr.coverage([
        {"check": " code ", "runs": 2, "checked": 5, "skipped": [{"path": "a.lock"}, {"reason": "no path"}, "x"],
         "notes": None},
        {"check": "tests", "runs": "many", "checked": -1},
        {"check": "", "runs": 1}, "junk", {"runs": 1},
    ])
    assert found == [
        {"check": "code", "runs": 2, "checked": 5, "skipped": [{"path": "a.lock", "reason": ""}], "notes": ""},
        {"check": "tests", "runs": 1, "checked": 0, "skipped": [], "notes": ""},
    ]
    assert cr.coverage(None) == cr.coverage("x") == []


def test_a_check_listed_twice_keeps_what_it_did_most():
    found = cr.coverage([{"check": "code", "runs": 1, "checked": 9}, {"check": "code", "runs": 2, "checked": 4}])
    assert [(c["runs"], c["checked"]) for c in found] == [(2, 4)]


def test_counts_for_the_history():
    assert cr.coverage_counts({"coverage": cr.coverage(REPORT)}) == {"reruns": 1, "skipped": 1, "checks": 2,
                                                                         "gaps": 0}
    assert cr.coverage_counts({}) == {"reruns": 0, "skipped": 0, "checks": 0, "gaps": 0}


def test_rows_say_what_each_check_covered_and_left_out():
    rows = cr.coverage_rows({"coverage": cr.coverage(REPORT)}, {"code": "Technical correctness"})
    assert rows[0] == ("Technical correctness", "12 files · ran 2 times (it left files out the first time) · 1 left out",
                       ["pnpm-lock.yaml: A lock file.", "Read the callers too."])
    assert rows[1] == ("tests", "3 files", [])


def test_a_long_list_of_left_out_files_is_cut_and_counted():
    skipped = [{"path": f"f{i}", "reason": "r"} for i in range(cr.SKIPPED_SHOWN + 3)]
    [(_, text, detail)] = cr.coverage_rows({"coverage": cr.coverage([{"check": "code", "skipped": skipped}])})
    assert len(detail) == cr.SKIPPED_SHOWN + 1 and detail[-1] == "and 3 more left out"


def test_the_follow_up_counts_comments_and_a_routed_out_check_says_so():
    rows = cr.coverage_rows({"coverage": [{"check": "followup", "runs": 1, "checked": 1, "skipped": [], "notes": ""}],
                             "routing": [{"check": "tests", "reason": "No source or test files changed."}]})
    assert rows == [("followup", "1 earlier comment", []), ("tests", "not run", ["No source or test files changed."])]


def test_a_finished_review_keeps_its_coverage_and_logs_the_counts(app, monkeypatch):
    job, result = finish_review(app, monkeypatch, {"summary": "S", "comments": [], "coverage": REPORT})
    assert job["status"] == "done"
    assert job["coverage"] == {"reruns": 1, "skipped": 1, "checks": 2, "gaps": 0}
    assert [c["check"] for c in result["coverage"]] == ["code", "tests"]
    with open(m_history(app)) as f:
        event = [json.loads(line) for line in f][-1]
    assert event["event"] == "review" and event["coverage"] == {"reruns": 1, "skipped": 1, "checks": 2, "gaps": 0}


def test_a_review_without_a_report_still_reads(app, monkeypatch):
    job, result = finish_review(app, monkeypatch, {"summary": "S", "comments": []})
    assert result["coverage"] == [] and job["coverage"] == {"reruns": 0, "skipped": 0, "checks": 0, "gaps": 0}


def m_history(app):
    import pr_reviewer as m
    return m.history_path()


def test_gaps_are_read_tolerantly_and_listed_once():
    found = cr.gaps([{"check": "docs", "what": " The design tool. ", "impact": "Layout unchecked."},
                     {"check": "docs", "what": "The design tool.", "impact": "Layout unchecked."},
                     {"what": "x"}, {"check": "code"}, {"what": ""}, "junk"])
    assert found == [{"check": "docs", "what": "The design tool.", "impact": "Layout unchecked."},
                     {"check": "", "what": "x", "impact": ""}]
    assert cr.gaps(None) == []


def test_a_gap_shows_in_the_coverage_block_for_the_reviewer():
    result = {"gaps": cr.gaps([{"check": "docs", "what": "The design tool.", "impact": "Layout unchecked."}])}
    assert cr.coverage_rows(result, {"docs": "Docs alignment"}) == [
        ("Docs alignment", "couldn't check: The design tool.", ["Layout unchecked."])]


def test_gaps_are_kept_with_the_review(app, monkeypatch):
    job, result = finish_review(app, monkeypatch, {"summary": "S", "comments": [], "gaps": [
        {"check": "docs", "what": "The design tool.", "impact": "Layout unchecked."}]})
    assert job["coverage"]["gaps"] == 1 and result["gaps"][0]["what"] == "The design tool."
