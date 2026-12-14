"""What the app works out about a change before the agents read it: kinds, the manifest, the diffs, the docs index and
the repo profile."""
import json
import os
import subprocess

import pytest

import context_files as cf
import profile as repo_profiles
import pr_reviewer as m
from test_config import cli


@pytest.mark.parametrize("path, kind", [
    ("src/app.ts", "source"), ("main.py", "source"), ("pkg/util.go", "source"),
    ("src/app.test.ts", "test"), ("src/app.spec.tsx", "test"), ("tests/helpers.py", "test"),
    ("pkg/test_thing.py", "test"), ("pkg/thing_test.go", "test"), ("src/__mocks__/api.ts", "test"),
    ("app/src/FooTest.java", "test"), ("e2e/login.ts", "test"),
    ("README.md", "docs"), ("docs/guide.md", "docs"), ("LICENSE", "docs"), ("CHANGELOG", "docs"),
    ("package.json", "config"), ("config/app.yaml", "config"), (".github/workflows/ci.yml", "config"),
    ("Dockerfile", "config"), ("vite.config.ts", "config"), (".env.example", "config"),
    ("pnpm-lock.yaml", "lock-or-generated"), ("Cargo.lock", "lock-or-generated"), ("go.sum", "lock-or-generated"),
    ("dist/app.js", "lock-or-generated"), ("web/app.min.js", "lock-or-generated"), ("api/x.pb.go", "lock-or-generated"),
    ("assets/logo.png", "asset"), ("fonts/a.woff2", "asset"), ("docs/diagram.svg", "asset"),
    ("tools/build/make.py", "source"),
])
def test_the_kind_of_a_file(path, kind):
    assert cf.classify(path) == kind


def test_a_repo_can_name_its_own_kinds_first():
    assert cf.classify("qa/a.rb") == "source"
    assert cf.classify("qa/a.rb", {"test": ["qa/**"]}) == "test"
    assert cf.classify("gen/api.ts", {"lock-or-generated": ["gen/**"]}) == "lock-or-generated"


@pytest.mark.parametrize("pattern, path, matches", [
    ("**/*.ts", "a.ts", True), ("**/*.ts", "src/deep/a.ts", True), ("**/*.ts", "a.tsx", False),
    ("src/*.ts", "src/a.ts", True), ("src/*.ts", "src/x/a.ts", False), ("src/**", "src/x/a.ts", True),
    ("*.md", "docs/a.md", True), ("docs/*.md", "other/docs/a.md", False), ("{a,b}/x.py", "b/x.py", True),
    ("{a,b}/x.py", "c/x.py", False), ("a?.py", "ab.py", True), ("a?.py", "a/.py", False), ("./src/*.ts", "src/a.ts", True),
    ("", "a", False),
])
def test_globs(pattern, path, matches):
    assert cf.glob_match(pattern, path) is matches


NAME_STATUS = "M\0src/a.ts\0A\0src/new.ts\0D\0old.md\0R095\0src/before.ts\0src/after.ts\0C100\0a.py\0b.py\0T\0link\0"
NUMSTAT = ("3\t1\tsrc/a.ts\0" "10\t0\tsrc/new.ts\0" "0\t7\told.md\0" "1\t1\t\0src/before.ts\0src/after.ts\0"
           "0\t0\t\0a.py\0b.py\0" "-\t-\tassets/x.png\0" "2\t2\tlink\0")


def test_the_manifest_is_built_from_gits_two_listings():
    entries = {e["path"]: e for e in cf.build_manifest(NAME_STATUS, NUMSTAT)}
    assert list(entries) == ["src/a.ts", "src/new.ts", "old.md", "src/after.ts", "b.py", "link"]
    assert entries["src/a.ts"] == {"path": "src/a.ts", "status": "modified", "previous_path": None, "similarity": None,
                                   "additions": 3, "deletions": 1, "binary": False, "kind": "source"}
    assert entries["old.md"]["status"] == "deleted" and entries["old.md"]["kind"] == "docs"
    assert (entries["src/after.ts"]["status"], entries["src/after.ts"]["previous_path"],
            entries["src/after.ts"]["similarity"], entries["src/after.ts"]["additions"]) == ("renamed", "src/before.ts",
                                                                                              95, 1)
    assert entries["b.py"]["status"] == "copied" and entries["link"]["status"] == "type-changed"


def test_a_binary_file_has_no_line_counts():
    [entry] = cf.build_manifest("A\0assets/x.png\0", "-\t-\tassets/x.png\0")
    assert entry["binary"] and entry["additions"] is None and entry["kind"] == "asset"


def test_a_diff_is_split_by_file_whatever_the_path():
    text = (
        "diff --git a/src/a.ts b/src/a.ts\n--- a/src/a.ts\n+++ b/src/a.ts\n@@ -1 +1 @@\n-x\n+y\n"
        "diff --git a/old.md b/old.md\ndeleted file mode 100644\n--- a/old.md\n+++ /dev/null\n@@ -1 +0,0 @@\n-gone\n"
        "diff --git a/b.bin b/b.bin\nBinary files a/b.bin and b/b.bin differ\n"
        "diff --git a/s/before.ts b/s/after.ts\nsimilarity index 90%\nrename from s/before.ts\nrename to s/after.ts\n"
        '--- a/s/before.ts\n+++ b/s/after.ts\n@@ -1 +1 @@\n-1\n+2\n'
        'diff --git "a/caf\\303\\251.ts" "b/caf\\303\\251.ts"\n--- "a/caf\\303\\251.ts"\n+++ "b/caf\\303\\251.ts"\n@@ -1 +1 @@\n-a\n+b\n'
    )
    assert sorted(cf.split_diff(text)) == ["b.bin", "café.ts", "old.md", "s/after.ts", "src/a.ts"]
    assert "-gone" in cf.split_diff(text)["old.md"]


def test_a_lock_files_diff_is_left_out_and_a_long_one_is_cut():
    [lock] = cf.build_manifest("M\0pnpm-lock.yaml\0", "900\t800\tpnpm-lock.yaml\0")
    assert "left out" in cf.diff_text(lock, {"pnpm-lock.yaml": "x" * 10})
    [src] = cf.build_manifest("M\0a.py\0", "1\t1\ta.py\0")
    assert cf.diff_text(src, {}) .startswith("(no diff was recorded")
    assert "cut here" in cf.diff_text(src, {"a.py": "y" * (cf.DIFF_LIMIT + 5)})


def test_diffs_are_written_under_their_folder_only(tmp_path):
    entries = cf.build_manifest("M\0src/a.ts\0", "1\t1\tsrc/a.ts\0") + [
        {"path": "../escape", "kind": "source", "additions": 1, "deletions": 0}]
    assert cf.write_diffs(str(tmp_path / "diffs"), entries, "diff --git a/src/a.ts b/src/a.ts\n+++ b/src/a.ts\n+x\n") == 1
    assert (tmp_path / "diffs" / "src" / "a.ts.patch").read_text().endswith("+x\n")
    assert not (tmp_path / "escape.patch").exists()


def test_front_matter_and_globs():
    assert cf.front_matter("---\napplyTo: '**/*.ts, **/*.tsx'\nalwaysApply: true\n---\nbody") == {
        "applyTo": "**/*.ts, **/*.tsx", "alwaysApply": "true"}
    assert cf.front_matter("no front matter") == {}
    assert cf.split_globs("**/*.ts, src/{a,b}/*.py") == ["**/*.ts", "src/{a,b}/*.py"]


def test_the_docs_index_lists_what_applies_and_the_profiles_rules():
    head = ["README.md", "AGENTS.md", "src/README.md", "src/a/b.ts", "other/README.md", ".github/instructions/ts.md",
            ".github/instructions/py.md", ".cursor/rules/always.mdc", "docs/review/rules.md"]
    base = head + ["docs/review/old.md"]
    entries = cf.build_manifest("M\0src/a/b.ts\0", "1\t1\tsrc/a/b.ts\0")
    files = {".github/instructions/ts.md": "---\napplyTo: '**/*.ts'\n---\n",
             ".github/instructions/py.md": "---\napplyTo: '**/*.py'\n---\n",
             ".cursor/rules/always.mdc": "---\nalwaysApply: true\n---\n"}
    text = cf.docs_index(head, base, entries, lambda p: files.get(p, ""), ["docs/review/*.md"])
    assert "`AGENTS.md`" in text and "`src/README.md`: 1 changed file under it" in text
    assert "other/README.md" not in text
    assert "`.github/instructions/ts.md` (`**/*.ts`): 1 changed file" in text and "py.md" not in text
    assert "`.cursor/rules/always.mdc`: always" in text
    assert "`docs/review/rules.md`" in text and "`docs/review/old.md`" in text and "git show <base>" in text


def test_the_docs_index_says_when_no_rules_are_named_or_none_match():
    entries = cf.build_manifest("M\0a.py\0", "1\t1\ta.py\0")
    assert "None are named" in cf.docs_index(["a.py"], ["a.py"], entries, lambda p: "")
    assert "matches a file on the base branch" in cf.docs_index(["a.py"], ["a.py"], entries, lambda p: "", ["x/*.md"])


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                            GIT_COMMITTER_EMAIL="t@t"))


def test_write_all_on_a_real_checkout(tmp_path):
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "docs" / "review").mkdir(parents=True)
    (repo / "src" / "a.ts").write_text("one\ntwo\n")
    (repo / "pnpm-lock.yaml").write_text("a\n")
    (repo / "README.md").write_text("hi\n")
    (repo / "docs" / "review" / "rules.md").write_text("Check x.\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "checkout", "-qb", "feature")
    (repo / "src" / "a.ts").write_text("one\nTWO\nthree\n")
    (repo / "src" / "new.test.ts").write_text("t\n")
    (repo / "pnpm-lock.yaml").write_text("b\nc\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "change")
    work = tmp_path / "work"
    entries = cf.write_all(str(work), str(repo), "origin/main", {"rules": ["docs/review/*.md"]})
    assert {e["path"]: e["kind"] for e in entries} == {
        "pnpm-lock.yaml": "lock-or-generated", "src/a.ts": "source", "src/new.test.ts": "test"}
    saved = json.loads((work / "context" / "manifest.json").read_text())
    assert [e["path"] for e in saved] == [e["path"] for e in entries]
    patch = (work / "context" / "diffs" / "src" / "a.ts.patch").read_text()
    assert "+TWO" in patch and "@@ -2 +2,2 @@" in patch  # no context lines
    assert "left out" in (work / "context" / "diffs" / "pnpm-lock.yaml.patch").read_text()
    index = (work / "context" / "docs-index.md").read_text()
    assert "`README.md`" in index and "`docs/review/rules.md`" in index


def test_the_profile_is_validated_and_edited():
    assert repo_profiles.validate(None, "a/b") == {} and repo_profiles.validate({"rules": []}, "a/b") == {}
    with pytest.raises(ValueError, match="rules"):
        repo_profiles.validate({"rules": "docs/*.md"}, "a/b")
    with pytest.raises(ValueError, match="kinds"):
        repo_profiles.validate({"kinds": {"nonsense": ["x"]}}, "a/b")
    with pytest.raises(ValueError, match="unknown"):
        repo_profiles.validate({"surprise": 1}, "a/b")
    edited = repo_profiles.edit({}, rules=["docs/*.md", "docs/*.md"], kinds=[("test", "spec/**")])
    assert edited == {"rules": ["docs/*.md"], "kinds": {"test": ["spec/**"]}}
    assert repo_profiles.edit(edited, rules=["docs/*.md"], kinds=[("test", "spec/**")], remove=True) == {}
    with pytest.raises(ValueError, match="file kind"):
        repo_profiles.edit({}, kinds=[("what", "x")])


def test_the_profile_command(config_path, capsys):
    cli(capsys, "add", "acme/web")
    assert cli(capsys, "profile", "acme/web") == "(empty)"
    assert cli(capsys, "profile", "acme/web", "--rules", "docs/review/*.md", ".github/review.md") == (
        "rules: docs/review/*.md, .github/review.md")
    assert "test files: spec/**" in cli(capsys, "profile", "Acme/Web", "--kind", "test", "spec/**")
    assert m.load_config()["repos"][0]["profile"]["rules"] == ["docs/review/*.md", ".github/review.md"]
    assert cli(capsys, "list").splitlines()[:3] == ["acme/web", "  rules: docs/review/*.md, .github/review.md",
                                                     "  test files: spec/**"]
    assert cli(capsys, "profile", "acme/web", "--rules", "docs/review/*.md", ".github/review.md", "--remove",
               ).strip() == "test files: spec/**"
    with pytest.raises(SystemExit):
        cli(capsys, "profile", "other/repo")
    assert m.repo_profile(m.load_config(), "acme/web#4") == {"kinds": {"test": ["spec/**"]}}
    assert m.repo_profile(m.load_config(), "other/repo#4") == {}


def test_a_bad_profile_is_a_config_error(config_path):
    config_path.write_text(json.dumps({"repos": [{"owner": "a", "repo": "b", "profile": {"rules": "x"}}]}))
    with pytest.raises(ValueError, match="rules"):
        m.load_config()
