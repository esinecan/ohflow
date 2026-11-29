---
name: ohflow
description: @DESCRIPTION@
---

# ohflow

This skill installs ohflow @VERSION@ on this computer and then hands over to ohflow's full skill. The command-line tool, the references and the scripts come from the GitHub release `@TAG@`.

## Install ohflow @VERSION@ once

The install folder is `~/.ohflow/releases/@VERSION@/ohflow`. When it holds `SKILL.md`, go to "Use ohflow".

Otherwise, tell the user that the installer downloads `manifest.json` and `ohflow-@VERSION@.zip` (@SIZE@ MB) once from the release @RELEASE@, and that it unpacks the ZIP only if the ZIP's SHA-256 equals the package SHA-256 in that `manifest.json`, which is `@SHA256@`. Run the installer only after the user agrees. Pass this program on standard input to Python 3.11 or later, as `python3 -`, or as `python -` where `python3` is missing:

```python
import hashlib, io, json, os, pathlib, tempfile, urllib.request, zipfile

version = "@VERSION@"
release = "@RELEASE@"
target = pathlib.Path.home() / ".ohflow" / "releases" / version


def fetch(name):
    with urllib.request.urlopen(f"{release}/{name}", timeout=300) as response:
        return response.read()


if not (target / "ohflow" / "SKILL.md").is_file():
    if target.exists():
        raise SystemExit(f"{target} exists without ohflow/SKILL.md. Move it away, then run the installer again.")
    manifest = json.loads(fetch("manifest.json"))
    package = manifest["package"]
    if manifest.get("version") != version or package.get("file") != f"ohflow-{version}.zip":
        raise SystemExit(f"{release}/manifest.json describes another release. Nothing was installed.")
    data = fetch(package["file"])
    if hashlib.sha256(data).hexdigest() != package["sha256"]:
        raise SystemExit(f"{package['file']} has another SHA-256 than its manifest.json lists. Nothing was installed.")
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        entries = bundle.infolist()
        outside = [e.filename for e in entries if not e.filename.startswith("ohflow/") or ".." in e.filename.split("/")]
        if outside:
            raise SystemExit(f"{outside[0]} lies outside ohflow/. Nothing was installed.")
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = pathlib.Path(tempfile.mkdtemp(prefix=f".{version}-", dir=target.parent))
        for info in entries:
            path = bundle.extract(info, staging)
            if (info.external_attr >> 16) & 0o777:
                os.chmod(path, (info.external_attr >> 16) & 0o777)
    os.replace(staging, target)
print(target / "ohflow")
```

The installer prints the install folder. It writes nothing outside `~/.ohflow/releases/`, and it never clones a repository.

## Use ohflow

Read `SKILL.md` in the install folder and follow it. Each path that file names is relative to the install folder, so run its scripts from there. ohflow needs Python 3.11 or later, git with a commit identity, bash (Git Bash on Windows) and the signed-in command-line tool of each step's harness: `claude`, `codex` or `pi`.
