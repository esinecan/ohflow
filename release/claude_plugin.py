"""Generate the Claude plugin and the directory plugin from one verified bundle, and keep each on its branch."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

from release import channels, openai_plugin
from release.package import encoded, smoke_installed, verify

BRANCH = "claude-plugin"
DIRECTORY_BRANCH = "claude-directory"
SKILL = "skills/ohflow"
TEMPLATE = "release/claude"
DIRECTORY_TEMPLATE = "release/claude-directory"
ICON = "release/openai/assets/logo.png"
CATALOG = ".claude-plugin/marketplace.json"
LEFT_OUT = ("tests", ".github", "release")
IMAGES = {".png": (b"\x89PNG\r\n\x1a\n", b"IEND\xaeB`\x82"), ".jpg": (b"\xff\xd8", b"\xff\xd9"),
          ".jpeg": (b"\xff\xd8", b"\xff\xd9"), ".gif": (b"GIF8", b";"), ".webp": (b"RIFF", b"")}
FONTS = {".woff", ".woff2", ".ttf", ".otf"}
MAX_FILES = 512
MAX_TEXT = 256 * 1024
MAX_FILE = 5 * 1024 * 1024
NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?")
DEVICE = re.compile(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?")
SYSTEM = {".DS_Store", "Thumbs.db", "desktop.ini", "__MACOSX"}
LOCKS = ("package-lock.json", "npm-shrinkwrap.json", "bun.lock", "bun.lockb")
UNVERIFIED = {".md", ".txt", ".json", ".yaml", ".yml", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico"}
INSTRUCTIONS = {"CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"}
PACKAGES = {"package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
            "pnpm-workspace.yaml", "bun.lock", "bun.lockb", ".npmrc", "bunfig.toml", "uv.toml", "uv.lock",
            "pyproject.toml", "Pipfile", "Pipfile.lock", "poetry.lock", "requirements.txt"}
RUNS_CODE = {"hooks", "bin", ".mcp.json", ".lsp.json"}
TOKEN = re.compile(r"@[A-Z0-9]+@")


def bundle_files(bundle):
    manifest = verify(bundle)
    files = {}
    with zipfile.ZipFile(bundle / manifest["package"]["file"]) as archive:
        for info in archive.infolist():
            mode = 0o755 if (info.external_attr >> 16) & 0o111 else 0o644
            files[info.filename[len("ohflow/"):]] = (archive.read(info), mode)
    return manifest, files


def metadata(template, version):
    data = json.loads(template)
    if "version" in data:
        raise ValueError(f"{TEMPLATE}/plugin.json must leave version to the release")
    return {**data, "version": version}


def catalog(meta):
    return {"name": meta["name"], "description": meta.get("description", ""),
            "owner": {"name": meta["author"]["name"]},
            "plugins": [{"name": meta["name"], "source": "./", "description": meta.get("description", "")}]}


def skill_files(files):
    return {f"{SKILL}/{name}": entry for name, entry in files.items() if PurePosixPath(name).parts[0] not in LEFT_OUT}


def checked(tree):
    problems = check(tree) + (openai_plugin.check(tree) if openai_plugin.MANIFEST in tree else [])
    if problems:
        raise ValueError("The plugin breaks directory rules: " + "; ".join(problems))
    return dict(sorted(tree.items()))


def tree_for(version, files):
    template = {name[len(TEMPLATE) + 1:]: data for name, (data, _) in files.items()
                if name.startswith(TEMPLATE + "/")}
    if set(template) != {"plugin.json", "README.md"}:
        raise ValueError(f"{TEMPLATE}/ must hold exactly plugin.json and README.md")
    meta = metadata(template["plugin.json"], version)
    source = json.loads(files["RELEASE.json"][0])["source_sha"]
    extra = {}
    if f"{openai_plugin.TEMPLATE}/plugin.json" in files:
        extra = openai_plugin.entries(files, meta, source)
        extra[CATALOG] = (encoded(catalog(meta)), 0o644)
    tree = {".claude-plugin/plugin.json": (encoded(meta), 0o644),
            "README.md": (template["README.md"], 0o644),
            "LICENSE": (files["LICENSE"][0], 0o644),
            **extra, **skill_files(files)}
    return checked(tree)


def filled(template, values):
    text = template.decode("utf-8")
    for token, value in values.items():
        text = text.replace(token, value)
    left = sorted(set(TOKEN.findall(text)))
    if left:
        raise ValueError(f"{DIRECTORY_TEMPLATE}/ names unknown values: {', '.join(left)}")
    return text.encode("utf-8")


def skill_description(skill):
    head = skill.decode("utf-8").split("\n---", 1)[0]
    line = next((line for line in head.splitlines() if line.startswith("description: ")), None)
    if line is None:
        raise ValueError("SKILL.md has no description line in its front matter")
    return line[len("description: "):]


def directory_tree(manifest, files, size):
    template = {name[len(DIRECTORY_TEMPLATE) + 1:]: data for name, (data, _) in files.items()
                if name.startswith(DIRECTORY_TEMPLATE + "/")}
    if not template:
        return None
    if set(template) != {"SKILL.md", "README.md"}:
        raise ValueError(f"{DIRECTORY_TEMPLATE}/ must hold exactly SKILL.md and README.md")
    meta = metadata(files[f"{TEMPLATE}/plugin.json"][0], manifest["version"])
    package = manifest["package"]
    if package["file"] != f"ohflow-{manifest['version']}.zip":
        raise ValueError(f"The directory installer expects ohflow-{manifest['version']}.zip, not {package['file']}")
    release = f"{meta['repository']}/releases/download/{manifest['tag']}"
    values = {"@VERSION@": manifest["version"], "@SHA256@": package["sha256"], "@SIZE@": f"{size / 1e6:.1f}",
              "@TAG@": manifest["tag"], "@RELEASE@": release, "@URL@": f"{release}/{package['file']}",
              "@DESCRIPTION@": skill_description(files["SKILL.md"][0])}
    tree = {".claude-plugin/plugin.json": (encoded(meta), 0o644),
            "README.md": (filled(template["README.md"], values), 0o644),
            "LICENSE": (files["LICENSE"][0], 0o644),
            f"{SKILL}/SKILL.md": (filled(template["SKILL.md"], values), 0o644),
            f"{SKILL}/RELEASE.json": (files["RELEASE.json"][0], 0o644)}
    if ICON in files:
        tree[".claude-plugin/icon.png"] = (files[ICON][0], 0o644)
    problems = check(tree) + check_directory(tree)
    if problems:
        raise ValueError("The directory plugin breaks directory rules: " + "; ".join(problems))
    return dict(sorted(tree.items()))


def generate_directory(bundle):
    manifest, files = bundle_files(bundle)
    return manifest, directory_tree(manifest, files, (bundle / manifest["package"]["file"]).stat().st_size)


def generate(bundle):
    manifest, files = bundle_files(bundle)
    plugin = manifest.get("plugin")
    if not plugin:
        return manifest, tree_for(manifest["version"], files)
    tree = openai_plugin.read((bundle / plugin["file"]).read_bytes())
    if {name: entry for name, entry in tree.items() if name.startswith(SKILL + "/")} != skill_files(files):
        raise ValueError(f"{plugin['file']} holds other skill files than {manifest['package']['file']}")
    return manifest, checked(tree)


def words(markdown):
    return len(re.sub(r"(?ms)^```.*?^```[^\n]*", "", markdown).split())


def is_text(data):
    if b"\0" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def check(tree):
    try:
        meta = json.loads(tree[".claude-plugin/plugin.json"][0])
    except (KeyError, ValueError):
        return [".claude-plugin/plugin.json is missing or is not JSON"]
    problems = []
    if not isinstance(meta.get("name"), str) or not NAME.fullmatch(meta["name"]):
        problems.append("plugin.json name must be lowercase letters, digits and hyphens, up to 64")
    problems += [f"plugin.json lacks {key}" for key in ("description", "author", "version") if not meta.get(key)]
    if CATALOG in tree:
        try:
            listing = json.loads(tree[CATALOG][0])
        except ValueError:
            listing = {}
        listing = listing if isinstance(listing, dict) else {}
        plugins = listing.get("plugins")
        entry = plugins[0] if isinstance(plugins, list) and len(plugins) == 1 and isinstance(plugins[0], dict) else {}
        if (listing.get("name") != meta.get("name") or not isinstance(listing.get("owner"), dict)
                or not listing["owner"].get("name") or entry.get("name") != meta.get("name")
                or entry.get("source") != "./"):
            problems.append(f"{CATALOG} must list only this plugin, from ./, with an owner")
    readme = tree.get("README.md")
    if not readme or words(readme[0].decode("utf-8", "replace")) < 40:
        problems.append("README.md needs 40 words outside code blocks")
    if "LICENSE" not in tree and not meta.get("license"):
        problems.append("the plugin needs a LICENSE file or a license field")
    if len(tree) > MAX_FILES:
        problems.append(f"{len(tree)} files: more than {MAX_FILES} holds every version for a reviewer")
    if "CLAUDE.md" in tree:
        problems.append("CLAUDE.md at the plugin root never loads")
    if "package.json" in tree and any(lock in tree for lock in LOCKS):
        problems.append("a package.json with a lockfile at the plugin root is held for a reviewer")
    folded = {}
    for name, (data, _) in tree.items():
        path = PurePosixPath(name)
        if path.parts[0] == "bin":
            problems.append("a top-level bin/ stops claude.ai and Cowork from installing the plugin")
        for depth, part in enumerate(path.parts, 1):
            if (part in SYSTEM or ":" in part or part != part.rstrip(". ") or DEVICE.fullmatch(part)):
                problems.append(f"{name}: a name that Windows or macOS refuses")
            prefix = "/".join(path.parts[:depth])
            other = folded.setdefault(prefix.lower(), prefix)
            if other != prefix:
                problems.append(f"{prefix} and {other} differ only by case")
        suffix = path.suffix.lower()
        if len(data) >= MAX_FILE:
            problems.append(f"{name}: {len(data)} bytes, at or over 5 MiB")
        if suffix in IMAGES:
            head, tail = IMAGES[suffix]
            if not data.startswith(head) or not data.endswith(tail):
                problems.append(f"{name}: an incomplete image is held for a reviewer")
            continue
        if suffix in FONTS:
            continue
        if len(data) > MAX_TEXT:
            problems.append(f"{name}: {len(data)} bytes, over 256 KiB, is held for a reviewer")
        if not is_text(data):
            problems.append(f"{name}: a binary file is held for a reviewer")
        elif path.name == ".gitattributes" and rewriting_attributes(data.decode("utf-8")):
            problems.append(f"{name}: export-ignore, export-subst and filter stop validation")
    return sorted(set(problems))


def check_directory(tree):
    problems = []
    for name, (data, _) in tree.items():
        path = PurePosixPath(name)
        if path.suffix.lower() not in UNVERIFIED and path.name != "LICENSE":
            problems.append(f"{name}: an organization that is not Verified ships only Markdown, text, JSON, YAML "
                            "and images")
        if data.startswith(b"#!"):
            problems.append(f"{name}: a file that starts with #! needs a Verified organization")
        if path.name in INSTRUCTIONS:
            problems.append(f"{name}: CLAUDE.md, CLAUDE.local.md and AGENTS.md need a Verified organization")
        if path.name in PACKAGES or (path.name.startswith("requirements") and path.suffix == ".txt"):
            problems.append(f"{name}: a package-manager file needs a Verified organization")
        if path.parts[0] in RUNS_CODE:
            problems.append(f"{name}: hooks, servers and bin/ run code, which needs a Verified organization")
    return sorted(set(problems))


def installer(tree):
    text = tree[f"{SKILL}/SKILL.md"][0].decode("utf-8").replace("\r\n", "\n")
    blocks = re.findall(r"(?ms)^```python\n(.*?)^```", text)
    if len(blocks) != 1:
        raise ValueError(f"{SKILL}/SKILL.md must hold one python block, the installer")
    return blocks[0]


def run_installer(program, home, release=None):
    if release is not None:
        named = re.search(r'(?m)^release = ".*"$', program)
        if not named:
            raise ValueError("The installer names no release")
        program = program.replace(named.group(0), f"release = {json.dumps(release)}")
    home.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    done = subprocess.run([sys.executable, "-I", "-"], input=program.encode("utf-8"), env=env,
                          capture_output=True, timeout=600)
    if done.returncode:
        raise ValueError("The installer failed: " + done.stderr.decode("utf-8", errors="replace").strip())
    return Path(done.stdout.decode("utf-8").strip().splitlines()[-1])


def smoke_directory(directory, bundle):
    tree = read(directory)
    problems = check(tree) + check_directory(tree)
    if problems:
        raise ValueError("The directory plugin breaks directory rules: " + "; ".join(problems))
    manifest = verify(bundle)
    if json.loads(tree[f"{SKILL}/RELEASE.json"][0])["version"] != manifest["version"]:
        raise ValueError(f"{directory} holds another version than {bundle}")
    program = installer(tree)
    with tempfile.TemporaryDirectory(prefix="ohflow-claude-directory-") as scratch:
        root = Path(scratch)
        home = root / "home"
        installed = run_installer(program, home, bundle.resolve().as_uri())
        expected = home / ".ohflow" / "releases" / manifest["version"] / "ohflow"
        if not (installed / "SKILL.md").is_file() or not installed.samefile(expected):
            raise ValueError(f"The installer put ohflow in {installed}, not {expected}")
        if not run_installer(program, home, (root / "absent").as_uri()).samefile(installed):
            raise ValueError("A second installer run must reuse the install")
        if os.name != "nt":
            with zipfile.ZipFile(bundle / manifest["package"]["file"]) as archive:
                lost = [info.filename for info in archive.infolist() if (info.external_attr >> 16) & 0o111
                        and not os.access(installed.parent / info.filename, os.X_OK)]
            if lost:
                raise ValueError("The installer lost the executable mode of " + ", ".join(lost))
        work = root / "work"
        work.mkdir()
        smoke_installed(installed, work)
    return manifest


def rewriting_attributes(text):
    for line in text.splitlines():
        if line.strip().startswith("#"):
            continue
        for token in line.split()[1:]:
            if not token.startswith(("-", "!")) and token.split("=", 1)[0] in ("export-ignore", "export-subst", "filter"):
                return True
    return False


def blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def git_mode(mode):
    return "100755" if mode & 0o111 else "100644"


def tree_sha(tree):
    root = {}
    for name, (data, mode) in tree.items():
        *folders, leaf = name.split("/")
        node = root
        for folder in folders:
            node = node.setdefault(folder, {})
        node[leaf] = (git_mode(mode), blob_sha(data))

    def hashed(node):
        entries = []
        for name, value in node.items():
            if isinstance(value, dict):
                entries.append(((name + "/").encode(), b"40000 " + name.encode() + b"\0" + bytes.fromhex(hashed(value))))
            else:
                entries.append((name.encode(), value[0].encode() + b" " + name.encode() + b"\0" + bytes.fromhex(value[1])))
        body = b"".join(entry for _, entry in sorted(entries))
        return hashlib.sha1(b"tree %d\0" % len(body) + body).hexdigest()

    return hashed(root)


def write(tree, out):
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"{out} already holds files")
    for name, (data, mode) in tree.items():
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(mode)


def read(directory):
    return {path.relative_to(directory).as_posix(): (path.read_bytes(), 0o755 if path.stat().st_mode & 0o111 else 0o644)
            for path in sorted(directory.rglob("*")) if path.is_file()}


def smoke(directory):
    problems = check(read(directory))
    if problems:
        raise ValueError("The Claude plugin breaks directory rules: " + "; ".join(problems))
    with tempfile.TemporaryDirectory(prefix="ohflow-claude-plugin-") as scratch:
        root = Path(scratch)
        shutil.copytree(directory, root / "plugin")
        smoke_installed(root / "plugin" / SKILL, root)


def generation(version):
    return int(version.rsplit(".", 1)[1])


def tip_identity(api, commit, branch):
    tree = api.request(f"/git/commits/{commit}")["tree"]["sha"]
    listing = api.request(f"/git/trees/{tree}?recursive=1")
    entry = next((e for e in listing["tree"] if e["path"] == f"{SKILL}/RELEASE.json"), None)
    if listing.get("truncated") or entry is None:
        raise ValueError(f"{branch} holds no readable {SKILL}/RELEASE.json. Restore the managed branch.")
    blob = api.request(f"/git/blobs/{entry['sha']}")
    return tree, json.loads(base64.b64decode(blob["content"]))


def publish(reader, writer, repository, bundle, branch=BRANCH, build=generate):
    manifest, tree = build(bundle)
    if tree is None:
        return None
    expected = tree_sha(tree)
    version, source = manifest["version"], manifest["source_sha"]
    result = {"version": version, "source_sha": source, "branch": branch}
    current = reader.request(f"/git/ref/heads/{branch}", missing=True)
    parent = current["object"]["sha"] if current else None
    if parent:
        held_tree, held = tip_identity(reader, parent, branch)
        if generation(held["version"]) > generation(version):
            return {**result, "result": "stale", "commit": parent, "tree": held_tree,
                    "url": f"https://github.com/{repository}/commit/{parent}"}
        if held["version"] == version:
            if held_tree != expected or held.get("source_sha") != source:
                raise ValueError(f"{branch} already holds {version} with other content. Never overwrite it.")
            return {**result, "result": "same", "commit": parent, "tree": held_tree,
                    "url": f"https://github.com/{repository}/commit/{parent}"}
    source_tree = reader.request(f"/git/commits/{source}")["tree"]["sha"]
    known = {e["sha"] for e in reader.request(f"/git/trees/{source_tree}?recursive=1")["tree"] if e["type"] == "blob"}
    entries = []
    for name, (data, mode) in tree.items():
        sha = blob_sha(data)
        if sha not in known:
            created = writer.request("/git/blobs", "POST", {"content": base64.b64encode(data).decode("ascii"),
                                                             "encoding": "base64"})
            if created["sha"] != sha:
                raise ValueError(f"Blob readback differs: {name}")
            known.add(sha)
        entries.append({"path": name, "mode": git_mode(mode), "type": "blob", "sha": sha})
    made = writer.request("/git/trees", "POST", {"tree": entries})["sha"]
    if made != expected:
        raise ValueError("The created tree differs from the generated plugin")
    message = (f"ohflow {version} from {source}\n\nGenerated by release.claude_plugin from ohflow-v{version}. "
               "Change ohflow on main, never on this branch.\n")
    commit = writer.request("/git/commits", "POST", {"message": message, "tree": made,
                                                     "parents": [parent] if parent else []})["sha"]
    if parent:
        writer.request(f"/git/refs/heads/{branch}", "PATCH", {"sha": commit, "force": False})
    else:
        writer.request("/git/refs", "POST", {"ref": f"refs/heads/{branch}", "sha": commit})
    if reader.request(f"/git/ref/heads/{branch}")["object"]["sha"] != commit:
        raise ValueError(f"{branch} ref readback differs. Retry the original run.")
    return {**result, "result": "advance" if parent else "create", "commit": commit, "tree": made,
            "url": f"https://github.com/{repository}/commit/{commit}"}


def publish_directory(reader, writer, repository, bundle):
    return publish(reader, writer, repository, bundle, DIRECTORY_BRANCH, generate_directory)


def record(bundle, records, promotion):
    promoted = json.loads(promotion.read_bytes())
    written = promoted.get("claude_directory") or promoted.get("claude_plugin")
    if not written:
        return None
    branch = written["branch"]
    note = (f"{written['result']}: {branch} commit {written['commit']} holds {written['version']} from "
            f"{written['source_sha']}. The directory scans the branch, and Anthropic's publish setting decides "
            "when the version goes live. Read the listing state in the developer portal.")
    observed = {"version": None, "source_sha": None, "ref": branch, "package_sha256": None}
    return channels.observe(bundle, records, "anthropic", "unknown", written["url"], note, observed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    build.add_argument("--bundle", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("--directory", action="store_true", help="build the Markdown plugin for the directory")
    sub.add_parser("smoke").add_argument("--tree", type=Path, required=True)
    listing = sub.add_parser("smoke-directory")
    listing.add_argument("--tree", type=Path, required=True)
    listing.add_argument("--bundle", type=Path, required=True)
    note = sub.add_parser("record")
    note.add_argument("--bundle", type=Path, required=True)
    note.add_argument("--records", type=Path, required=True)
    note.add_argument("--promotion", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "build":
            manifest, tree = (generate_directory if args.directory else generate)(args.bundle)
            if tree is None:
                raise ValueError(f"{args.bundle} holds no {DIRECTORY_TEMPLATE}/")
            write(tree, args.out)
            print(f"CLAUDE {'DIRECTORY' if args.directory else 'PLUGIN'} OK: {manifest['version']} "
                  f"{manifest['source_sha']} {len(tree)} files, tree {tree_sha(tree)}")
        elif args.command == "smoke":
            smoke(args.tree)
            print(f"CLAUDE PLUGIN SMOKE OK: {args.tree}")
        elif args.command == "smoke-directory":
            manifest = smoke_directory(args.tree, args.bundle)
            print(f"CLAUDE DIRECTORY SMOKE OK: {args.tree} installed {manifest['package']['file']} and ran its skill")
        else:
            result = record(args.bundle, args.records, args.promotion)
            print("CLAUDE PLUGIN RECORD: " + (result["attempts"][-1]["note"] if result else "no plugin write to record"))
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"CLAUDE PLUGIN FAIL: {error}\n{(error.stdout or b'').decode('utf-8', errors='replace')}\n"
                    f"{(error.stderr or b'').decode('utf-8', errors='replace')}\n")
    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as error:
        parser.exit(1, f"CLAUDE PLUGIN FAIL: {error}\n")


if __name__ == "__main__":
    main()
