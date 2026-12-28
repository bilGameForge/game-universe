"""Index existing model files without executing source code or following links."""

import hashlib
import json
import math
import os
import re
import stat
from pathlib import Path

FORMATS = frozenset(
    "glb gltf fbx obj stl 3mf usd usdz usda usdc ply blend dae abc vrm".split()
)
SKIP = frozenset("node_modules venv __pycache__ graphify-out fixtures".split())
MAX_SIDE = 4 * 1024 * 1024
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
CONVERSION = re.compile(
    r"tripo_convert_([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})(?:_[a-z0-9_-]+)?",
    re.I,
)


def _obj(x):
    return x if isinstance(x, dict) else {}


def _items(x):
    return x if isinstance(x, list) else []


def _safe(x, length=240):
    if not isinstance(x, str):
        return ""
    # Drop URLs, data URIs and obvious credential material rather than indexing it.
    if re.search(
        r"(?i)://|\bdata:|\bbearer\s|\b(?:token|secret|api[_-]?key|password)\s*[:=]|\b(?:msy|tsk|sk)[_-][\w-]{8,}",
        x,
    ):
        return ""
    return " ".join(x.split())[:length]


def _open(path):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise ValueError("expected a regular file")
    return os.fdopen(fd, "rb")


def _side(path, warn):
    try:
        with _open(path) as f:
            raw = f.read(MAX_SIDE + 1)
        if len(raw) > MAX_SIDE:
            raise ValueError("oversized metadata")
        return _obj(json.loads(raw))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        warn(f"Skipped unreadable metadata: {path}")
        return {}


def _digest(path, cached):
    with _open(path) as f:
        before = os.fstat(f.fileno())
        stamp, size = before.st_mtime_ns, before.st_size
        if not size:
            raise ValueError("empty model")
        digest = cached.get("sha256")
        if (
            cached.get("mtime_ns") != stamp
            or cached.get("size") != size
            or not isinstance(digest, str)
            or not re.fullmatch("[0-9a-f]{64}", digest)
        ):
            h = hashlib.sha256()
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
            digest = h.hexdigest()
        after = path.lstat()
        if (before.st_dev, before.st_ino, before.st_ctime_ns, size, stamp) != (
            after.st_dev,
            after.st_ino,
            after.st_ctime_ns,
            after.st_size,
            after.st_mtime_ns,
        ):
            raise ValueError("model changed during indexing")
    return digest, size, stamp


def _provider(row):
    for field in ("provider", "generator", "source"):
        name = _safe(row.get(field)).lower()
        if name in ("meshy", "meshy-mcp"):
            return "meshy"
        if name in ("tripo", "tripo3d", "tripo-studio"):
            return "tripo"
    return ""


def _describe(path, files, digest, size, stamp, get, warn):
    ext = path.suffix[1:].lower()
    tags, sources = set(), []
    name = path.stem
    default_role = "model" if ext == "glb" else "model-" + ext

    def source(provider, row, *, role=default_role, kind="", cost=None):
        if provider not in ("meshy", "tripo"):
            return
        tags.add(provider)
        task_id = (
            row.get("task_id")
            or row.get("job_id")
            or row.get("jobId")
            or row.get("taskId")
        )
        if (
            not isinstance(task_id, str)
            or not ID.fullmatch(task_id)
            or task_id.lower() in ("unknown", "none", "null")
            or not _safe(task_id)
        ):
            return
        info = {
            "provider": provider,
            "id": task_id,
            "role": role,
            "kind": _safe(row.get("task_type") or row.get("taskType") or kind)
            or "model",
        }
        for key, value in (
            ("prompt", row.get("prompt")),
            (
                "created",
                row.get("created_at") or row.get("createdAt") or row.get("submittedAt"),
            ),
            ("model", row.get("model_id") or row.get("aiModel")),
            ("game", row.get("game")),
            ("license", row.get("license")),
            ("stage", row.get("stage")),
            ("plan", row.get("plan")),
            ("visibility", row.get("visibility")),
        ):
            clean = _safe(value, 2000 if key == "prompt" else 240)
            if clean:
                info[key] = clean
        image = row.get("image_sha256")
        if isinstance(image, str) and re.fullmatch("[a-f0-9]{64}", image):
            info["image_sha256"] = image
        credits = row.get("credits", row.get("consumedCredits"))
        if isinstance(credits, dict):
            credits = credits.get("reported")
        for key, value in (("credits", credits), ("cost", cost)):
            if (
                type(value) in (int, float)
                and 0 <= value <= 1e12
                and math.isfinite(value)
            ):
                info[key] = value
        if "cost" in info:
            info["currency"] = "USD"
        if "credits" in info and row.get("credits_source") == "estimate":
            info["estimatedCredits"] = info.pop("credits")
        if info not in sources:
            sources.append(info)

    def matches(row):
        if row.get("sha256") not in (None, digest) or row.get("bytes") not in (
            None,
            size,
        ):
            warn(f"Metadata mismatch: {path}")
            return False
        return True

    if path.name.lower().startswith("meshy_ai_"):
        tags.add("meshy")
    conversion = CONVERSION.fullmatch(path.stem)
    if conversion:
        source(
            "tripo",
            {"task_id": conversion[1]},
            kind="convert",
            role="conversion-" + ext,
        )

    for provider in ("meshy", "tripo"):
        for prefix in (path.stem, path.name):
            side = get(path.parent / (prefix + "." + provider + ".json"))
            if (
                side
                and side.get("glb", path.name) == path.name
                and matches(side)
                and side.get("status", "SUCCEEDED")
                in ("SUCCEEDED", "succeeded", "success")
            ):
                source(provider, side)

    pipe = get(path.parent / (path.name + ".pipeline.json"))
    if pipe and matches(pipe):
        prov = _obj(pipe.get("provenance"))
        for provider in ("meshy", "tripo"):
            meta = _obj(prov.get(provider))
            if meta:
                source(provider, meta, kind="image-to-3d", cost=pipe.get("cost_usd"))
        if _provider(pipe):
            source(_provider(pipe), prov, cost=pipe.get("cost_usd"))

    task = get(path.parent / "task.json")
    if task and (
        task.get("file") == path.name or (not task.get("file") and len(files) == 1)
    ):
        # Tripo Studio exports carry a creation task, a model and sometimes a separate
        # conversion task. Do not substitute the model ID for either task ID.
        studio = all(
            task.get(k) for k in ("model_id", "task_id", "model_version", "settings")
        )
        if matches(task):
            source(
                _provider(task) or ("tripo" if studio else ""),
                task,
                kind="studio" if studio else "",
            )

    asset = get(path.parent / "asset.json")
    for file in _items(asset.get("files")):
        if _obj(file).get("path") == path.name and matches(file):
            name = _safe(asset.get("name")) or name
            tags.update(_safe(t) for t in _items(asset.get("tags"))[:128])
            prov = _obj(asset.get("provenance"))
            if _safe(prov.get("game")):
                tags.add("game:" + _safe(prov["game"]))
            if _safe(asset.get("license")):
                tags.add("license:" + _safe(asset["license"]))
            source(
                _provider(prov),
                dict(prov, license=asset.get("license")),
                kind=prov.get("tool"),
            )
            break

    manifest = get(path.parent / "manifest.json")
    for model in _items(manifest.get("models")):
        if _obj(model).get("file") == path.name and matches(model):
            prov = _obj(model.get("provenance"))
            # A normalized copy may differ from the original provider download.
            role = (
                "normalized"
                if prov.get("sourceSha256", digest) != digest
                else default_role
            )
            source(_provider(prov), prov, role=role)
            break

    meta = get(path.parent / "metadata.json")
    tasks = [
        row
        for row in _items(meta.get("tasks"))
        if _obj(row).get("task_id")
        and path.name in _items(row.get("files"))
        and row.get("status", "SUCCEEDED") in ("SUCCEEDED", "succeeded", "success")
    ]
    if tasks and (
        "root_task_id" in meta
        or path.parent.parent.name == "meshy_output"
        or _provider(meta) == "meshy"
    ):
        task = max(tasks, key=lambda row: _safe(row.get("created_at")))
        # Project history only enriches the root task. It cannot bind arbitrary
        # downloads or the outputs of later rigging/animation tasks.
        if (
            task.get("task_id") == meta.get("root_task_id")
            and path.parent.parent.name == "meshy_output"
        ):
            history = get(path.parent.parent / "history.json")
            for row in _items(history.get("projects")):
                if (
                    _obj(row).get("folder") == path.parent.name
                    and row.get("root_task_id") == task["task_id"]
                ):
                    task = {**row, **task}
                    break
        if matches(task):
            source("meshy", task)

    return dict(
        path=str(path),
        sha256=digest,
        mtime_ns=stamp,
        size=size,
        ext=ext,
        name=name,
        tags=sorted(tags - {""}),
        sources=sources,
    )


def _model(file):
    p = Path(file)
    return p.suffix[1:].lower() in FORMATS or (
        p.suffix.lower() == ".zip" and p.name.lower().startswith(("meshy_", "tripo_"))
    )


def scan(roots, cached, warn, *, studio=None):
    """Yield private catalog rows for directories or explicit model paths."""
    seen = set()
    for raw in roots:
        root = Path(os.path.abspath(Path(raw).expanduser()))
        try:
            if root.resolve(strict=True) != root:
                warn(f"Skipping symlink root: {root}")
                continue
            explicit = root.is_file()
            if explicit:
                if not _model(root.name):
                    warn(f"Unsupported model: {root}")
                    continue
                walks = [(root.parent, [], os.listdir(root.parent))]
            elif root.is_dir():
                walks = os.walk(root, onerror=lambda e: warn(str(e)))
            else:
                warn(f"Skipping special file: {root}")
                continue
        except (OSError, RuntimeError) as e:
            warn(str(e))
            continue
        for folder, dirs, names in walks:
            base = Path(folder)
            dirs[:] = sorted(
                d
                for d in dirs
                if d not in SKIP
                and not d.startswith(".")
                and not (base / d).is_symlink()
            )
            if ".universe-ignore" in names:
                dirs.clear()
                continue
            files = sorted(
                f
                for f in names
                if (_model(f) or (studio and Path(f).suffix.lower() == ".zip"))
                and not (base / f).is_symlink()
            )
            if not files:
                continue
            sides = {}

            def get(path):
                if path not in sides:
                    sides[path] = _side(path, warn)
                return sides[path]

            for file in files:
                path = base / file
                if path in seen or (explicit and path != root):
                    continue
                seen.add(path)
                try:
                    digest, size, stamp = _digest(path, cached.get(str(path), {}))
                    row = _describe(path, files, digest, size, stamp, get, warn)
                    if studio:
                        row["tags"] = sorted(
                            set(row["tags"]) | {studio, "studio-export"}
                        )
                    yield row
                except (OSError, ValueError) as e:
                    warn(f"Skipped {path}: {e}")
