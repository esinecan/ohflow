---
name: ohflow
description: @DESCRIPTION@
---

# ohflow

This skill installs ohflow @VERSION@ on this computer and then hands over to ohflow's full skill. The command-line tool, the references and the scripts come from the GitHub release `ohflow-v@VERSION@`.

## Install ohflow @VERSION@ once

The install folder is `~/.ohflow/releases/@VERSION@/ohflow`. When it holds `SKILL.md`, go to "Use ohflow".

Otherwise, tell the user that ohflow @VERSION@ downloads once, @SIZE@ MB from @URL@, into that folder, and that the installer refuses a download whose SHA-256 is not `@SHA256@`. Run the installer only after the user agrees. Pass this program on standard input to Python 3.11 or later, as `python3 -`, or as `python -` where `python3` is missing:

```python
import hashlib, os, pathlib, shutil, tempfile, urllib.request, zipfile

version = "@VERSION@"
url = "@URL@"
sha256 = "@SHA256@"
target = pathlib.Path.home() / ".ohflow" / "releases" / version
if not (target / "ohflow" / "SKILL.md").is_file():
    if target.exists():
        raise SystemExit(f"{target} exists without ohflow/SKILL.md. Move it away, then run the installer again.")
    data = urllib.request.urlopen(url, timeout=300).read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit(f"The download from {url} has another SHA-256. Nothing was installed.")
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = pathlib.Path(tempfile.mkdtemp(prefix=f".{version}-", dir=target.parent))
    archive = staging / "ohflow.zip"
    archive.write_bytes(data)
    with zipfile.ZipFile(archive) as bundle:
        for info in bundle.infolist():
            if not info.filename.startswith("ohflow/") or ".." in info.filename.split("/"):
                raise SystemExit(f"{info.filename} lies outside ohflow/. Nothing was installed.")
            path = bundle.extract(info, staging / "release")
            if (info.external_attr >> 16) & 0o777:
                os.chmod(path, (info.external_attr >> 16) & 0o777)
    os.replace(staging / "release", target)
    shutil.rmtree(staging)
print(target / "ohflow")
```

The installer prints the install folder. It writes nothing outside `~/.ohflow/releases/`.

## Use ohflow

Read `SKILL.md` in the install folder and follow it. Each path that file names is relative to the install folder, so run its scripts from there. ohflow needs Python 3.11 or later, git with a commit identity, bash (Git Bash on Windows) and the signed-in command-line tool of each step's harness: `claude`, `codex` or `pi`.
