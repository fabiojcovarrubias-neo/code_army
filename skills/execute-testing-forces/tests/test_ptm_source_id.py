"""source_id, on real git projects: which files it covers, and what it must never touch."""

from __future__ import annotations

import subprocess

import pytest
from ptm_backend import source_id


def test_source_id_covers_uncommitted_and_untracked_files_and_leaves_the_index_alone(project):
    index = project / ".git" / "index"
    before_index = index.read_bytes()
    clean = source_id(project)
    (project / "new.py").write_text("Z = 3\n")
    untracked = source_id(project)
    (project / "code.py").write_text("X = 2\n")
    edited = source_id(project)
    assert len({clean, untracked, edited}) == 3
    assert clean == subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=project, capture_output=True, text=True,
                                   check=True).stdout.strip()
    (project / ".gitignore").write_text("ignored.txt\n")
    with_ignore_rule = source_id(project)
    (project / "ignored.txt").write_text("cache\n")
    assert source_id(project) == with_ignore_rule
    assert index.read_bytes() == before_index
    status = subprocess.run(["git", "status", "-s"], cwd=project, capture_output=True, text=True, check=True).stdout
    assert "?? new.py" in status and " M code.py" in status


@pytest.mark.parametrize("setup", ["no git", "no commit"])
def test_source_id_refuses_a_folder_without_a_committed_git_tree(tmp_path, setup):
    folder = tmp_path / "plain"
    folder.mkdir()
    (folder / "code.py").write_text("X = 1\n")
    if setup == "no commit":
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True, capture_output=True)
    with pytest.raises(subprocess.CalledProcessError):
        source_id(folder)


def test_source_id_never_copies_a_secret_file_into_the_repository(project):
    secret = (".env", ".env.local", "sub/prod.env", "sub/UPPER.ENV", ".env.d/key", "prod.env/key")
    for rel in (*secret, "plain.txt"):
        (project / rel).parent.mkdir(exist_ok=True)
        (project / rel).write_text(f"fixture text of {rel}\n")
    source_id(project)

    def stored(rel: str) -> bool:
        blob = subprocess.run(["git", "hash-object", rel], cwd=project, capture_output=True, text=True, check=True)
        return subprocess.run(["git", "cat-file", "-e", blob.stdout.strip()], cwd=project,
                              capture_output=True).returncode == 0

    assert [rel for rel in (*secret, "plain.txt") if stored(rel)] == ["plain.txt"]
