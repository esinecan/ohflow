"""Defect 84: a clone of ohflow failed on Windows in a deep folder.

On 29.11.2026 the README's first command, `git clone -b release
https://github.com/esinecan/ohflow`, failed on Windows with `Filename too
long`. A dashboard fixture path was 144 characters long, so every clone root
longer than 114 characters failed. Git for Windows without `core.longpaths`
refuses a file whose full path reaches `WINDOWS_PATH_LIMIT` (260) characters
and a directory whose full path reaches `WINDOWS_DIRECTORY_LIMIT` (248).
Both boundaries were measured with git 2.47.1 on Windows 11, by cloning a
one-file repository into ever deeper folders.

A newcomer clones with git's defaults, so every path that git would commit
leaves room for a clone root of `CLONE_ROOT` (158) characters, the folder
`git clone` creates included. That gives a file path of at most 100
characters and a directory path of at most 88. A folder of 150 characters
plus the `ohflow` the clone adds fits. When a path breaks the limit, rename
it: a fixture keeps its bytes and its references follow the new name.
"""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

from ohflow.preflight import WINDOWS_PATH_LIMIT

SKILL = Path(__file__).resolve().parents[1]

WINDOWS_DIRECTORY_LIMIT = 248
CLONE_ROOT = 158
LONGEST_FILE = WINDOWS_PATH_LIMIT - 1 - 1 - CLONE_ROOT
LONGEST_DIRECTORY = WINDOWS_DIRECTORY_LIMIT - 1 - 1 - CLONE_ROOT


def committable_paths() -> list[str]:
    listed = subprocess.run(
        ["git", "-C", str(SKILL), "ls-files", "-z", "--cached", "--others",
         "--exclude-standard", "--", "."],
        capture_output=True, check=True).stdout
    return sorted({p for p in listed.decode("utf-8").split("\0") if p})


def directories_of(paths: list[str]) -> list[str]:
    found = set()
    for path in paths:
        parts = path.split("/")
        for depth in range(1, len(parts)):
            found.add("/".join(parts[:depth]))
    return sorted(found)


def over(paths: list[str], limit: int, kind: str) -> str:
    long = [f"  {len(p)}  {p}" for p in paths if len(p) > limit]
    if not long:
        return ""
    return (f"{len(long)} {kind} path(s) longer than {limit} characters break "
            f"a clone into a {CLONE_ROOT}-character folder on Windows:\n"
            + "\n".join(long))


class DeepWindowsClone(unittest.TestCase):

    def test_the_limits_follow_from_the_clone_root(self):
        self.assertEqual((LONGEST_FILE, LONGEST_DIRECTORY), (100, 88))

    def test_every_file_path_fits(self):
        paths = committable_paths()
        self.assertTrue(paths, "git listed no file")
        self.assertEqual(over(paths, LONGEST_FILE, "file"), "")

    def test_every_directory_path_fits(self):
        found = directories_of(committable_paths())
        self.assertEqual(over(found, LONGEST_DIRECTORY, "directory"), "")


if __name__ == "__main__":
    unittest.main()
