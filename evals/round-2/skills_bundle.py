"""The skills as the `with` side gets them: taken from one commit, checked, hashed, uploaded, deleted.

The test uploads a copy of each skill folder to the API account as a custom skill, and names
those copies, with a fixed version, in the request of the `with` side. The copies come from one
commit of this repository and never from the working tree, so the tested text has a fixed name.
After the test the copies are deleted from the account.
"""
from __future__ import annotations

import hashlib
import io
import pathlib
import re
import subprocess
import tarfile

SKILLS_COMMIT = "f4f2b00"  # main after pull request 16, the state round 2 tests
SKILL_NAMES = (
    "clinical-evidence-reviewer",
    "dental-author-disclosures",
    "dental-content-creator",
    "dental-evidence-report-artifact",
    "dental-evidence-retriever",
    "dental-image-generator",
    "dental-paper-fetch",
    "dental-statistical-forensics",
    "research-critic",
)
MAX_SKILL_BYTES = 30 * 1024 * 1024
MAX_NAME_CHARS = 64
MAX_DESCRIPTION_CHARS = 1024
RESERVED_WORDS = ("anthropic", "claude")
_KEY_LINE = re.compile(r"^([A-Za-z_][\w-]*):(.*)$")
_BLOCK_MARKS = (">", ">-", ">+", "|", "|-", "|+")


def _front_matter_block(skill_md: str):
    """The lines between the two `---` lines at the top, and the index of the closing line."""
    lines = skill_md.split("\n")
    if lines[0].strip() != "---":
        return None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return lines[1:index], index
    return None


def _entries(block: list) -> list:
    """Each top-level key with its own line and the indented lines that belong to it."""
    entries: list = []
    for line in block:
        found = _KEY_LINE.match(line)
        if found:
            entries.append((found.group(1), [line]))
        elif entries:
            entries[-1][1].append(line)
    return entries


def front_matter(skill_md: str) -> dict:
    """The top-level keys of a SKILL.md as text. Reads one-line values and folded or literal blocks."""
    found = _front_matter_block(skill_md)
    if found is None:
        return {}
    values = {}
    for key, lines in _entries(found[0]):
        first = lines[0].split(":", 1)[1].strip()
        rest = [line.strip() for line in lines[1:] if line.strip()]
        if first in _BLOCK_MARKS:
            value = (" " if first.startswith(">") else "\n").join(rest)
        else:
            value = " ".join([first] + rest).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
        values[key] = value
    return values


def drop_front_matter_keys(skill_md: str, keys) -> str:
    """The same SKILL.md without some top-level keys. The text under the front matter is not touched."""
    found = _front_matter_block(skill_md)
    if found is None or not keys:
        return skill_md
    block, end = found
    lines = skill_md.split("\n")
    kept = [line for key, own in _entries(block) if key not in keys for line in own]
    return "\n".join([lines[0]] + kept + lines[end:])


def bundle_files(folder, drop_keys=()) -> list:
    """Every file of a skill as (name, bytes). Names start at the skill folder, as the API asks.

    With `drop_keys` the skill's own SKILL.md goes without those keys of its front matter. That is
    for a key the API refuses. The folder itself is never changed.
    """
    folder = pathlib.Path(folder)
    paths = sorted(path for path in folder.rglob("*") if path.is_file())
    files = []
    for path in paths:
        data = path.read_bytes()
        if drop_keys and path == folder / "SKILL.md":
            data = drop_front_matter_keys(data.decode("utf-8"), drop_keys).encode("utf-8")
        files.append((path.relative_to(folder.parent).as_posix(), data))
    return sorted(files, key=lambda item: item[0])


def files_sha256(files: list) -> str:
    """One hash over the names and the bytes of a list of files."""
    digest = hashlib.sha256()
    for name, data in files:
        digest.update(f"{name}\0{len(data)}\0".encode())
        digest.update(data)
    return digest.hexdigest()


def bundle_sha256(folder, drop_keys=()) -> str:
    """The hash of a skill as it is sent."""
    return files_sha256(bundle_files(folder, drop_keys))


def skill_problems(folder, max_bytes: int = MAX_SKILL_BYTES) -> list:
    """Why the API would refuse this folder as a skill. Empty when it fits the published rules."""
    folder = pathlib.Path(folder)
    skill_file = folder / "SKILL.md"
    if not skill_file.is_file():
        return ["no SKILL.md"]
    meta = front_matter(skill_file.read_text(encoding="utf-8"))
    name, description = meta.get("name", ""), meta.get("description", "")
    problems = []
    reserved = [word for word in RESERVED_WORDS if word in name]
    if name != folder.name:
        problems.append(f"the name in SKILL.md is {name!r} but the folder is {folder.name!r}")
    elif not re.fullmatch(r"[a-z0-9-]+", name):
        problems.append(f"the name {name!r} must be lowercase letters, digits and hyphens only")
    elif len(name) > MAX_NAME_CHARS:
        problems.append(f"the name has {len(name)} characters, the limit is {MAX_NAME_CHARS}")
    elif reserved:
        problems.append(f"the name holds the reserved word {reserved[0]!r}")
    if not description:
        problems.append("the description is empty")
    elif len(description) > MAX_DESCRIPTION_CHARS:
        problems.append(f"the description has {len(description)} characters, the limit is {MAX_DESCRIPTION_CHARS}")
    size = sum(len(data) for _, data in bundle_files(folder))
    if size > max_bytes:
        problems.append(f"the folder has {size} bytes, the limit is {max_bytes}")
    return problems


def export_skills(repo, commit: str, dest, names=SKILL_NAMES) -> dict:
    """Unpack the named skill folders as they are in one commit. The working tree is never read."""
    dest = pathlib.Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise ValueError(f"{dest} is not empty")
    done = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", commit, "--", *names],
                          capture_output=True)
    if done.returncode != 0:
        raise ValueError("git archive failed: " + done.stderr.decode(errors="replace").strip())
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as archive:
        archive.extractall(dest, filter="data")
    return {name: dest / name for name in names}


def upload_skills(client, folders: dict, title_prefix: str, on_row=None, drop_keys=()) -> list:
    """Upload each folder as a custom skill. Returns, per skill, its id, its version and the hash of what was sent."""
    bad = {name: found for name, found in ((name, skill_problems(folder)) for name, folder in folders.items()) if found}
    if bad:
        raise ValueError("not uploaded: " + "; ".join(f"{name}: {', '.join(found)}" for name, found in sorted(bad.items())))
    manifest = []
    for name in sorted(folders):
        files = bundle_files(folders[name], drop_keys)
        title = f"{title_prefix}{name}"
        skill = client.skills.create(files=files, display_name=title)
        row = {"name": name, "skill_id": skill.id, "version": skill.latest_version_id, "display_name": title,
               "sha256": files_sha256(files), "files": len(files)}
        manifest.append(row)
        if on_row is not None:
            on_row(row)
    return manifest


def skills_param(manifest: list) -> list:
    """The `skills` part of the request of the `with` side: each uploaded copy at its fixed version."""
    return [{"type": "custom", "skill_id": row["skill_id"], "version": row["version"]} for row in manifest]


def _status(error):
    return getattr(error, "status_code", None)


def delete_skills(client, manifest: list) -> list:
    """Delete the uploaded copies from the account.

    The API has had two rules for this. Under one, a skill is deleted in one call and its versions
    go with it. Under the other, every version must be deleted first. The one call is tried first;
    if the API refuses it, the versions go first. A skill that is already gone counts as deleted.
    """
    deleted = []
    for row in manifest:
        skill_id = row["skill_id"]
        try:
            client.skills.delete(skill_id)
        except Exception as error:
            if _status(error) not in (400, 404, 409):
                raise
            if _status(error) != 404:
                for version in list(client.skills.versions.list(skill_id)):
                    try:
                        client.skills.versions.delete(version.id, skill_id=skill_id)
                    except Exception as refused:
                        if _status(refused) != 400:  # the only version left may not go without its skill
                            raise
                client.skills.delete(skill_id)
        deleted.append(skill_id)
    return deleted
