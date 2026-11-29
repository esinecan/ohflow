"""Add the Codex manifest and icon to the generated plugin, pack OpenAI's upload ZIP and check it."""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile
import unicodedata
import zipfile

from release import channels
from release.package import encoded, safe_name, smoke_installed, verify

TEMPLATE = "release/openai"
MANIFEST = ".codex-plugin/plugin.json"
CLAUDE_MANIFEST = ".claude-plugin/plugin.json"
CATALOG = ".agents/plugins/marketplace.json"
POLICY = {"installation": "AVAILABLE", "authentication": "ON_INSTALL"}
IDENTITY = ("name", "version", "description", "author", "homepage", "repository", "license", "keywords")
ROOT = "ohflow"
PORTAL = "https://platform.openai.com/plugins"
MARKETPLACE = "ohflow-smoke"
TEXT = {"displayName": 30, "shortDescription": 30, "longDescription": 4000, "developerName": 80}
URLS = ("websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL")
HTTPS = re.compile(r"https://[^\s@]+")
COLOR = re.compile(r"#[0-9A-Fa-f]{6}")
PNG = b"\x89PNG\r\n\x1a\n"
NOT_SUBMITTED = ("hooks", ".app.json", ".mcp.json", "mcp.json", "plugin.json")
MAX_ENTRIES = 5000
MAX_ARCHIVE = 100 * 1000 * 1000
MAX_ENTRY = 100 * 1024 * 1024
MAX_UNPACKED = 512 * 1024 * 1024
MAX_SEGMENTS = 20


def entries(files, claude_meta, source_sha):
    template = {name[len(TEMPLATE) + 1:]: data for name, (data, _) in files.items()
                if name.startswith(TEMPLATE + "/")}
    if "plugin.json" not in template:
        raise ValueError(f"{TEMPLATE}/plugin.json is missing")
    meta = json.loads(template.pop("plugin.json"))
    owned = sorted(set(meta) & set(IDENTITY))
    if owned:
        raise ValueError(f"{TEMPLATE}/plugin.json must leave {', '.join(owned)} to the Claude manifest and the release")
    openai = meta.setdefault("extensions", {}).setdefault("com.openai", {})
    openai["publication"] = {**openai.get("publication", {}),
                             "release_notes": f"ohflow {claude_meta['version']} from {source_sha}"}
    face = meta.get("interface", {})
    listing = {"name": claude_meta["name"], "interface": {"displayName": face.get("displayName", claude_meta["name"])},
               "plugins": [{"name": claude_meta["name"], "source": {"source": "local", "path": "./"},
                            "policy": POLICY, "category": face.get("category", "")}]}
    tree = {MANIFEST: (encoded({**{key: claude_meta[key] for key in IDENTITY if key in claude_meta}, **meta}), 0o644),
            CATALOG: (encoded(listing), 0o644)}
    for name, data in template.items():
        if PurePosixPath(name).parts[0] != "assets":
            raise ValueError(f"{TEMPLATE}/{name}: only plugin.json and assets/ belong in the OpenAI template")
        tree[name] = (data, 0o644)
    return tree


def png_side(data):
    if not data.startswith(PNG) or data[12:16] != b"IHDR":
        return None
    width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return width if width == height else None


def front_matter(text):
    front = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.S)
    if not front:
        return None
    fields = {}
    for key in ("name", "description"):
        found = re.search(rf"(?m)^{key}:[ \t]*(.*?)\r?$", front[1])
        fields[key] = found[1].strip().strip("'\"") if found else ""
    return fields


def check(tree):
    try:
        meta = json.loads(tree[MANIFEST][0])
    except (KeyError, ValueError):
        return [f"{MANIFEST} is missing or is not JSON"]
    problems = []
    claude = json.loads(tree[CLAUDE_MANIFEST][0]) if CLAUDE_MANIFEST in tree else {}
    problems += [f"{MANIFEST} {key} differs from {CLAUDE_MANIFEST}" for key in IDENTITY
                 if key in claude and meta.get(key) != claude[key]]
    problems += [f"{MANIFEST} lacks {key}" for key in ("name", "version", "description") if not meta.get(key)]
    if not isinstance(meta.get("author"), dict) or not meta["author"].get("name"):
        problems.append(f"{MANIFEST} lacks author.name")
    if len(meta.get("description", "")) > 4000:
        problems.append(f"{MANIFEST} description is over 4000 characters")
    if len(meta.get("keywords", [])) > 25:
        problems.append(f"{MANIFEST} has more than 25 keywords")
    if meta.get("skills") != "./skills/":
        problems.append(f'{MANIFEST} skills must be "./skills/"')
    if meta.get("requires_local_executor") is not True:
        problems.append("requires_local_executor must be true, because ohflow calls local programs and its listing is Desktop only")
    face = meta.get("interface") if isinstance(meta.get("interface"), dict) else {}
    for key, limit in TEXT.items():
        value = face.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            problems.append(f"interface.{key} needs 1 to {limit} characters")
    if not isinstance(face.get("category"), str) or not face["category"].strip():
        problems.append("interface.category is missing")
    labels = face.get("capabilities")
    if (not isinstance(labels, list) or len(labels) > 20
            or any(not isinstance(label, str) or not label or len(label) > 120 for label in labels)):
        problems.append("interface.capabilities needs at most 20 labels of up to 120 characters")
    for key in URLS:
        if key in face and (not isinstance(face[key], str) or not HTTPS.fullmatch(face[key]) or len(face[key]) > 1024):
            problems.append(f"interface.{key} must be an HTTPS URL of up to 1024 characters")
    prompts = face.get("defaultPrompt", [])
    prompts = [prompts] if isinstance(prompts, str) else prompts
    if (not isinstance(prompts, list) or len(prompts) > 3 or len(set(prompts)) != len(prompts)
            or any(not isinstance(p, str) or not p or len(p) > 128 for p in prompts)):
        problems.append("interface.defaultPrompt holds at most 3 unique prompts of up to 128 characters")
    problems += [f"interface.{key} must be #RRGGBB" for key in ("brandColor", "brandColorDark")
                 if key in face and not (isinstance(face[key], str) and COLOR.fullmatch(face[key]))]
    for key in ("composerIcon", "logo"):
        path = face.get(key)
        entry = tree.get(path[2:]) if isinstance(path, str) and path.startswith("./") else None
        side = png_side(entry[0]) if entry else None
        if entry is None or side is None or not 48 <= side <= 4096 or len(entry[0]) > 5 * 1024 * 1024:
            problems.append(f"interface.{key} must name a square PNG of 48 to 4096 pixels and up to 5 MiB in the plugin")
    if CATALOG in tree:
        try:
            listing = json.loads(tree[CATALOG][0])
        except ValueError:
            listing = {}
        listing = listing if isinstance(listing, dict) else {}
        plugins = listing.get("plugins")
        entry = plugins[0] if isinstance(plugins, list) and len(plugins) == 1 and isinstance(plugins[0], dict) else {}
        if (listing.get("name") != meta.get("name") or entry.get("name") != meta.get("name")
                or entry.get("source") != {"source": "local", "path": "./"}
                or entry.get("policy") != POLICY or not entry.get("category")):
            problems.append(f"{CATALOG} must list only this plugin, from ./, with its install policy and category")
    for name in tree:
        if PurePosixPath(name).parts[0] in NOT_SUBMITTED:
            problems.append(f"{name}: a public submission takes no hooks, app or MCP configuration, or root plugin.json")
    skills = {}
    for name, (data, _) in tree.items():
        parts = PurePosixPath(name).parts
        if parts[0] == "skills" and len(parts) == 3 and parts[2] == "SKILL.md":
            skills[parts[1]] = data
    if not skills:
        problems.append("the plugin holds no skills/<name>/SKILL.md")
    for folder, data in sorted(skills.items()):
        fields = front_matter(data.decode("utf-8", "replace"))
        if folder.startswith("."):
            problems.append(f"skills/{folder}: a hidden skill folder is not imported")
        if not fields or not fields["name"] or not fields["description"]:
            problems.append(f"skills/{folder}/SKILL.md needs name and description front matter")
            continue
        if len(fields["description"]) > 1024:
            problems.append(f"skills/{folder}/SKILL.md description is over 1024 characters")
        if len(f"{meta.get('name', '')}:{fields['name']}") > 64:
            problems.append(f"skills/{folder}: plugin and skill name together are over 64 characters")
    return sorted(set(problems))


def archive(tree):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_STORED) as packed:
        for name in sorted(tree):
            data, mode = tree[name]
            info = zipfile.ZipInfo(f"{ROOT}/{name}", date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (0o100000 | mode) << 16
            packed.writestr(info, data)
    return payload.getvalue()


def archive_problems(data):
    problems = []
    if len(data) > MAX_ARCHIVE:
        problems.append("the ZIP is over 100 MB")
    with zipfile.ZipFile(io.BytesIO(data)) as packed:
        infos = packed.infolist()
        if len(infos) > MAX_ENTRIES:
            problems.append(f"{len(infos)} entries: more than {MAX_ENTRIES}")
        if sum(info.file_size for info in infos) > MAX_UNPACKED:
            problems.append("the ZIP unpacks to more than 512 MiB")
        seen, tops = set(), set()
        for info in infos:
            name = info.filename
            segments = name.rstrip("/").split("/")
            tops.add(segments[0])
            if "\\" in name or name.startswith("/") or name != name.strip() or "" in segments or ".." in segments:
                problems.append(f"{name}: an unsafe entry path")
            if len(segments) > MAX_SEGMENTS:
                problems.append(f"{name}: more than {MAX_SEGMENTS} path segments")
            if info.file_size > MAX_ENTRY:
                problems.append(f"{name}: an entry over 100 MiB")
            if not info.is_dir() and len(segments) == 1:
                problems.append(f"{name}: a file beside the plugin folder")
            key = unicodedata.normalize("NFC", name).casefold()
            if key in seen:
                problems.append(f"{name}: two entries differ only by case or Unicode form")
            seen.add(key)
        if len(tops) != 1:
            problems.append(f"the ZIP needs exactly one top-level folder, not {sorted(tops)}")
    return sorted(set(problems))


def read(data):
    tree = {}
    with zipfile.ZipFile(io.BytesIO(data)) as packed:
        for info in packed.infolist():
            name = safe_name(info.filename)
            if not name.startswith(ROOT + "/") or (info.external_attr >> 16) & 0o170000 != 0o100000:
                raise ValueError(f"unexpected plugin ZIP entry: {name}")
            mode = 0o755 if (info.external_attr >> 16) & 0o111 else 0o644
            tree[name[len(ROOT) + 1:]] = (packed.read(info), mode)
    return dict(sorted(tree.items()))


def plugin_zip(bundle):
    manifest = verify(bundle)
    plugin = manifest.get("plugin")
    if not plugin:
        raise ValueError(f"manifest {manifest['version']} lists no plugin ZIP")
    data = (bundle / plugin["file"]).read_bytes()
    problems = archive_problems(data)
    tree = read(data)
    problems += check(tree)
    if problems:
        raise ValueError(f"{plugin['file']} breaks OpenAI's upload rules: " + "; ".join(problems))
    return manifest, plugin, tree


def command(*args, cwd=None, env=None):
    found = shutil.which("codex")
    if not found:
        raise ValueError("Install the Codex CLI, for example npm install --global @openai/codex, before the smoke")
    return subprocess.run([found, *args], cwd=cwd, env=env, check=True, capture_output=True, timeout=300)


def smoke(bundle):
    manifest, plugin, tree = plugin_zip(bundle)
    with tempfile.TemporaryDirectory(prefix="ohflow-codex-") as scratch:
        root = Path(scratch)
        own = CATALOG in tree
        source = root / "marketplace" if own else root / "marketplace" / "plugins" / ROOT
        for name, (data, mode) in tree.items():
            target = source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.chmod(mode)
        if own:
            market = json.loads(tree[CATALOG][0])["name"]
        else:
            market = MARKETPLACE
            listing = {"name": market, "interface": {"displayName": "ohflow release smoke"},
                       "plugins": [{"name": ROOT, "source": {"source": "local", "path": f"./plugins/{ROOT}"},
                                    "policy": POLICY, "category": "Developer Tools"}]}
            catalog = root / "marketplace" / CATALOG
            catalog.parent.mkdir(parents=True)
            catalog.write_bytes(encoded(listing))
        home, work = root / "codex-home", root / "work"
        home.mkdir()
        work.mkdir()
        env = dict(os.environ, CODEX_HOME=str(home))
        command("plugin", "marketplace", "add", str(root / "marketplace"), env=env)
        added = json.loads(command("plugin", "add", f"{ROOT}@{market}", "--json", env=env).stdout)
        if added.get("version") != manifest["version"]:
            raise ValueError(f"Codex installed version {added.get('version')}, not {manifest['version']}")
        installed = Path(added["installedPath"])
        prompt = command("debug", "prompt-input", "Use ohflow", cwd=work, env=env).stdout.decode("utf-8", "replace")
        if f"{ROOT}:{ROOT}" not in prompt:
            raise ValueError("Codex installed the plugin but its prompt lists no ohflow:ohflow skill")
        smoke_installed(installed / "skills" / ROOT, work)
    return manifest, plugin, market


def record(bundle, records, promotion, repository):
    result = json.loads(promotion.read_bytes())
    manifest = verify(bundle)
    plugin = manifest.get("plugin")
    if result.get("result") not in ("create", "advance", "same") or not plugin:
        return None
    url = f"https://github.com/{repository}/releases/download/{manifest['tag']}/{plugin['file']}"
    note = (f"Not marked for OpenAI. To list {manifest['version']}, upload {plugin['file']} (SHA-256 "
            f"{plugin['sha256']}) at {PORTAL}, submit it for review and publish the approved version. "
            "Every upload gets its own review.")
    observed = {"version": None, "source_sha": None, "ref": None, "package_sha256": None}
    return channels.observe(bundle, records, "openai", "manual_action", url, note, observed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "smoke"):
        sub.add_parser(name).add_argument("--bundle", type=Path, required=True)
    note = sub.add_parser("record")
    note.add_argument("--bundle", type=Path, required=True)
    note.add_argument("--records", type=Path, required=True)
    note.add_argument("--promotion", type=Path, required=True)
    note.add_argument("--repository", required=True)
    args = parser.parse_args()
    try:
        if args.command == "check":
            manifest, plugin, tree = plugin_zip(args.bundle)
            print(f"OPENAI PLUGIN OK: {plugin['file']} {manifest['version']} {len(tree)} files sha256 {plugin['sha256']}")
        elif args.command == "smoke":
            manifest, plugin, market = smoke(args.bundle)
            print(f"OPENAI PLUGIN SMOKE OK: Codex installed {plugin['file']} from marketplace {market} and ran ohflow:ohflow")
        else:
            result = record(args.bundle, args.records, args.promotion, args.repository)
            print("OPENAI PLUGIN RECORD: " + (result["attempts"][-1]["note"] if result else "no promoted plugin ZIP to record"))
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"OPENAI PLUGIN FAIL: {error}\n{(error.stdout or b'').decode('utf-8', errors='replace')}\n"
                    f"{(error.stderr or b'').decode('utf-8', errors='replace')}\n")
    except (ValueError, OSError, KeyError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        parser.exit(1, f"OPENAI PLUGIN FAIL: {error}\n")


if __name__ == "__main__":
    main()
