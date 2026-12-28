"""Private content-addressed storage, local inventory and read-only provider sync."""

import argparse
import fcntl
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path

from .universe import write

DEFAULT = Path.home() / ".local/state/game-universe/vault"
PROVIDERS = ("meshy", "tripo")
FIELDS = "provider id kind role prompt image_sha256 created credits cost currency status expires_at license model game character author estimatedCredits stage visibility plan".split()


def metadata(row):
    # Keep an allowlist. Signed links may also occur inside user-entered prompts.
    return {
        k: re.sub(r"https?://\S+", "[link]", v, flags=re.I)[:4096]
        if isinstance(v, str)
        else v
        for k, v in row.items()
        if k in FIELDS and isinstance(v, (str, int, float))
    }


@contextmanager
def database(home, writable=False):
    file = home / "catalog.sqlite3"
    if not writable:
        if not file.is_file():
            raise ValueError("Initialize the vault with index or scan first")
        with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            yield db
        return
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if home.stat().st_uid != os.getuid() or home.stat().st_mode & 0o077:
        raise ValueError("Vault home must be private (chmod 700)")
    with (home / "writer.lock").open("a") as lock:
        if writable:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Another vault writer is active") from None
        with closing(sqlite3.connect(home / "catalog.sqlite3")) as db:
            db.row_factory = sqlite3.Row
            db.executescript("""
            CREATE TABLE IF NOT EXISTS models (
                sha256 TEXT PRIMARY KEY, name TEXT, ext TEXT, bytes INTEGER, tags TEXT);
            CREATE TABLE IF NOT EXISTS locations (
                path TEXT PRIMARY KEY, sha256 TEXT, mtime_ns INTEGER, size INTEGER);
            CREATE TABLE IF NOT EXISTS origins (
                provider TEXT, id TEXT, role TEXT, ext TEXT, sha256 TEXT, data TEXT,
                PRIMARY KEY(provider,id,role,ext,sha256));
            CREATE TABLE IF NOT EXISTS jobs (
                provider TEXT, id TEXT, data TEXT, PRIMARY KEY(provider,id));
            CREATE TABLE IF NOT EXISTS last_sync (
                provider TEXT PRIMARY KEY, stamp TEXT, stats TEXT);
            CREATE TABLE IF NOT EXISTS roots (path TEXT PRIMARY KEY);
            """)
            with db:
                yield db


def digest(path):
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def valid(loc, deep=False):
    p = Path(loc["path"])
    try:
        st = p.stat()
        return (
            p.is_file()
            and p.resolve() == p
            and st.st_size == loc["size"]
            and (
                digest(p) == loc["sha256"]
                if deep
                else st.st_mtime_ns == loc["mtime_ns"]
            )
        )
    except (RuntimeError, OSError):
        return False


def source(db, h, ext, row):
    data = metadata(row)
    if not data.get("provider") or not data.get("id"):
        return
    key = (data["provider"], data["id"], data.get("role", "model"), ext, h)
    old = db.execute(
        "SELECT data FROM origins WHERE provider=? AND id=? AND role=? AND ext=? AND sha256=?",
        key,
    ).fetchone()
    if old:
        data = {**json.loads(old[0]), **{k: v for k, v in data.items() if v != ""}}
    db.execute(
        "INSERT OR REPLACE INTO origins VALUES (?,?,?,?,?,?)", (*key, json.dumps(data))
    )


def register(db, row):
    h = row["sha256"]
    if not re.fullmatch("[a-f0-9]{64}", h) or not re.fullmatch(
        "[a-z0-9]{1,12}", row["ext"]
    ):
        raise ValueError("Invalid model digest or extension")
    prev = db.execute("SELECT tags FROM models WHERE sha256=?", (h,)).fetchone()
    tags = sorted(set(row.get("tags", [])) | set(json.loads(prev[0]) if prev else []))
    db.execute(
        """INSERT INTO models VALUES (?,?,?,?,?) ON CONFLICT(sha256)
                  DO UPDATE SET tags=excluded.tags""",
        (h, row["name"], row["ext"], row["size"], json.dumps(tags)),
    )
    db.execute(
        "INSERT OR REPLACE INTO locations VALUES (?,?,?,?)",
        (str(row["path"]), h, row["mtime_ns"], row["size"]),
    )
    for item in row.get("sources", []):
        source(db, h, row["ext"], item)


def index(db, roots, warn):
    from .local_models import scan

    roots = [Path(os.path.abspath(Path(r).expanduser())) for r in roots]
    if any(p.resolve() != p for p in roots):
        raise ValueError("Use physical paths for model roots")
    if any(
        Path(db.execute("pragma database_list").fetchone()[2]).is_relative_to(p)
        for p in roots
    ):
        raise ValueError("Keep the vault outside indexed roots")
    cached = {r["path"]: dict(r) for r in db.execute("SELECT * FROM locations")}
    count = hits = 0
    home = Path(db.execute("pragma database_list").fetchone()[2]).parent
    inboxes = {home / "studio" / provider: provider for provider in PROVIDERS}
    normal = [p for p in roots if p not in inboxes]

    def inputs():
        yield from scan(normal, cached, warn)
        for path, provider in inboxes.items():
            if path in roots:
                yield from scan([path], cached, warn, studio=provider)

    for row in inputs():
        old = cached.get(str(row["path"]))
        hits += int(
            bool(
                old
                and old["size"] == row["size"]
                and old["mtime_ns"] == row["mtime_ns"]
            )
        )
        register(db, row)
        count += 1
    db.executemany("INSERT OR IGNORE INTO roots VALUES (?)", [(str(p),) for p in roots])
    return {"files": count, "unchanged": hits}


def rows(db):
    models = {}
    for row in db.execute("SELECT * FROM models ORDER BY name,sha256"):
        models[row["sha256"]] = dict(
            row, tags=json.loads(row["tags"]), paths=[], sources=[]
        )
    for r in db.execute("SELECT * FROM locations ORDER BY path"):
        if valid(r):
            models[r["sha256"]]["paths"].append(r["path"])
    for r in db.execute("SELECT sha256,data FROM origins ORDER BY provider,id,role"):
        models[r["sha256"]]["sources"].append(json.loads(r["data"]))
    return list(models.values())


def jobs(db):
    result = []
    for row in db.execute("SELECT data FROM jobs ORDER BY provider,id"):
        job = json.loads(row[0])
        job["local"] = sum(
            1
            for f in job["artifacts"]
            if available(db, job["provider"], job["id"], f["role"], f["ext"])
        )
        job["known_copies"] = sum(
            valid(r)
            for r in db.execute(
                "SELECT DISTINCT locations.* FROM locations JOIN origins USING(sha256) WHERE provider=? AND id=?",
                (job["provider"], job["id"]),
            )
        )
        result.append(job)
    return result


def last_sync(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='last_sync'").fetchone():
        return {}
    return {
        provider: dict(json.loads(stats), stamp=stamp)
        for provider, stamp, stats in db.execute("SELECT * FROM last_sync")
    }


def records(home):
    with database(home) as db:
        return rows(db)


def store(db, home, path, h, ext, name, tags=()):
    # Never replace an original or silently accept a changed archive object.
    if not re.fullmatch("[a-f0-9]{64}", h) or not re.fullmatch("[a-z0-9]{1,12}", ext):
        raise ValueError("Invalid object path")
    obj = home / "objects" / h[:2] / (h + "." + ext)
    if obj.resolve() != obj:
        raise ValueError("Unsafe archive path")
    obj.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if obj.is_symlink():
        raise ValueError("Unsafe object")
    if obj.exists():
        if digest(obj) != h:
            raise ValueError("Corrupt archive object " + h)
    else:
        os.replace(path, obj)
    st = obj.stat()
    register(
        db,
        dict(
            path=obj,
            sha256=h,
            ext=ext,
            size=st.st_size,
            mtime_ns=st.st_mtime_ns,
            name=name,
            tags=tags,
        ),
    )


@contextmanager
def temporary(home):
    fd, name = tempfile.mkstemp(dir=home, prefix=".partial-")
    os.close(fd)
    try:
        yield Path(name)
    finally:
        Path(name).unlink(missing_ok=True)


def archive(db, home, model):
    h = model["sha256"]
    if any(
        Path(p).is_relative_to(home / "objects") and digest(Path(p)) == h
        for p in model["paths"]
    ):
        return False
    if not model["paths"]:
        raise ValueError("No available copy of " + h)
    if shutil.disk_usage(home).free < model["bytes"] + 2 * 1024**3:
        raise ValueError("Archive needs 2 GiB of free space beyond this file")
    with temporary(home) as tmp:
        shutil.copyfile(model["paths"][0], tmp)
        if digest(tmp) != h:
            raise ValueError("Source changed while copying")
        store(db, home, tmp, h, model["ext"], model["name"])
    return True


def available(db, provider, task, role, ext, expected=None):
    if expected:
        query, args = "SELECT * FROM locations WHERE sha256=?", (expected,)
    else:
        query = """SELECT locations.* FROM locations JOIN origins USING(sha256)
                 WHERE provider=? AND id=? AND role=? AND ext=?"""
        args = provider, task, role, ext
    for loc in db.execute(query, args):
        if valid(loc):
            return loc["sha256"]


def sync(db, home, items, download, *, dry=False, limit=None):
    stats = dict(
        warnings=0,
        tasks=0,
        skipped=0,
        downloaded=0,
        unavailable=0,
        failed=0,
        deferred=0,
    )
    for task in items:
        provider, tid = task["provider"], task["id"]
        fields = metadata(task)
        files = task.get("files", [])
        stats["tasks"] += 1
        stats["warnings"] += len(task.get("warnings", []))
        fields["warnings"] = task.get("warnings", [])[:40]
        fields["artifacts"] = [{k: f[k] for k in ("role", "ext")} for f in files]
        db.execute(
            "INSERT OR REPLACE INTO jobs VALUES (?,?,?)",
            (provider, tid, json.dumps(fields)),
        )
        db.commit()
        if not files:
            stats["unavailable"] += 1
        for f in files:
            role, ext = f["role"], f["ext"]
            if not re.fullmatch("[a-z0-9]{1,12}", ext):
                raise ValueError("Unsafe extension")
            expected = f.get("sha256")
            h = available(db, provider, tid, role, ext, expected)
            try:
                if h:
                    stats["skipped"] += 1
                elif dry or (
                    limit is not None and stats["downloaded"] + stats["failed"] >= limit
                ):
                    stats["deferred"] += 1
                    continue
                else:
                    with temporary(home) as tmp:
                        if shutil.disk_usage(home).free < 2 * 1024**3:
                            raise OSError("Insufficient storage reserve")
                        with tmp.open("wb") as out:
                            download(f["url"], out)
                        with tmp.open("rb") as fp:
                            head = fp.read(12)
                        if not head or (
                            ext == "glb"
                            and (
                                head[:8] != b"glTF\x02\0\0\0"
                                or int.from_bytes(head[8:12], "little")
                                != tmp.stat().st_size
                            )
                        ):
                            raise ValueError("Invalid download")
                        h = digest(tmp)
                        if expected and h != expected:
                            raise ValueError("Digest mismatch")
                        if not available(db, provider, tid, role, ext, h):
                            store(
                                db,
                                home,
                                tmp,
                                h,
                                ext,
                                f"{provider} {tid} {role}",
                                [provider, role],
                            )
                        stats["downloaded"] += 1
                source(db, h, ext, dict(fields, role=role))
                db.commit()
            except (OSError, ValueError, RuntimeError) as exc:
                db.rollback()
                stats["failed"] += 1
                # Provider exceptions can include signed URLs.
                print(f"{provider} {tid} {role}: {type(exc).__name__}", file=sys.stderr)
    return stats


def load_keys(provider):
    var = provider.upper() + "_API_KEY"
    if os.environ.get(var):
        return
    file = Path.home() / (
        ".meshy-api-key.env" if provider == "meshy" else ".tripo3d.env"
    )
    if not file.exists():
        return
    st = file.lstat()
    if (
        file.is_symlink()
        or not file.is_file()
        or st.st_uid != os.getuid()
        or st.st_mode & 0o077
    ):
        raise ValueError("Use an owner-only provider key file")
    for line in file.read_text().splitlines():
        name, sep, value = line.removeprefix("export ").partition("=")
        if name.strip() == var and sep:
            os.environ[var] = value.strip().strip('"').strip("'")
            return


def search(models, query):
    # Controlled vocabulary expansion, deterministic and offline.
    groups = json.loads(Path(__file__).with_name("model-terms.json").read_text())
    terms = re.findall(r"\w+", query.casefold())
    synonyms = {t: set(g) for g in groups for t in g}
    ranked = []
    for m in models:
        text = json.dumps(m, ensure_ascii=False).casefold()
        words = set(re.findall(r"[^\W_]+", text))
        scores = [
            2 if t in text else int(bool(synonyms.get(t, set()) & words)) for t in terms
        ]
        if all(scores):
            ranked.append((sum(scores), m))
    return [m for _, m in sorted(ranked, key=lambda r: -r[0])]


def preflight(models, request):
    """Return review candidates only. Never disclose prompts or private paths."""
    if not isinstance(request, dict) or request.get("provider") not in PROVIDERS:
        raise ValueError("Expected a provider request")

    def field(key):
        value = request.get(key) or ""
        if not isinstance(value, str) or len(value) > 8192:
            raise ValueError("Invalid preflight field")
        return value.strip()

    name = Path(field("name")).stem
    prompt = field("prompt")
    task = field("task_id")
    image = field("image_sha256").lower()
    if image and not re.fullmatch("[a-f0-9]{64}", image):
        raise ValueError("Invalid image digest")
    if not any((name, prompt, task, image)):
        raise ValueError("No searchable input. Review the vault before proceeding")
    hits = set()
    for model in models:
        for src in model["sources"]:
            if (
                (
                    task
                    and src.get("provider") == request["provider"]
                    and src.get("id") == task
                )
                or (
                    prompt
                    and str(src.get("prompt", "")).strip().casefold()
                    == prompt.casefold()
                )
                or (image and src.get("image_sha256") == image)
            ):
                hits.add(model["sha256"])
        if image and model["sha256"] == image:
            hits.add(image)
    # Search descriptive metadata only. Directory names can match an entire library.
    descriptions = [
        dict(
            sha256=m["sha256"],
            name=m["name"],
            tags=m["tags"],
            prompts=[s.get("prompt", "") for s in m["sources"]],
        )
        for m in models
    ]
    for hint in [name, prompt]:
        words = re.findall(r"[^\W_]+", hint.casefold())
        if words:
            hits.update(m["sha256"] for m in search(descriptions, " ".join(words)))
    return {"matches": [h[:16] for h in sorted(hits)[:20]], "total": len(hits)}


def graph(models):
    doc = dict(
        version=1, nodes=[dict(id="library.vault", name="Model Vault")], edges=[]
    )
    for m in models:
        if not m["paths"]:
            continue
        key = "asset.vault." + m["sha256"]
        doc["nodes"].append(
            dict(
                id=key,
                name=m["name"],
                tags=m["tags"],
                sha256=m["sha256"],
                format=m["ext"],
                bytes=m["bytes"],
                rights="review required",
            )
        )
        doc["edges"].append(["library.vault", "contains", key])
        for tag in m["tags"]:
            prefix, _, target = tag.partition(":")
            if prefix == "character" and target.startswith("character."):
                doc["edges"].append([key, "depicts", target])
            if prefix == "game" and target.startswith("game."):
                doc["edges"].append([target, "uses", key])
    return doc


def run(args):
    home = args.home.expanduser().resolve()
    cmd = args.cmd
    if cmd == "serve":
        from .viewer import serve

        serve(home, args.port)
        return
    with database(
        home,
        cmd not in ("preflight", "inventory", "search", "verify", "jobs", "lookup"),
    ) as db:
        if cmd == "studio":
            folders = [home / "studio" / provider for provider in PROVIDERS]
            for folder in folders:
                if folder.resolve() != folder:
                    raise ValueError("Unsafe Studio inbox")
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            warnings = []
            return dict(
                index(db, folders, warnings.append),
                inboxes=list(map(str, folders)),
                warnings=warnings,
            )
        if cmd == "index":
            for r in args.roots:
                if not r.expanduser().exists():
                    raise ValueError("Input not found: " + str(r))
            roots = args.roots or [r[0] for r in db.execute("SELECT path FROM roots")]
            if not roots:
                raise ValueError("Supply at least one model directory or file")
            warnings = []
            stats = index(db, roots, warnings.append)
            models = rows(db)
            return dict(stats, unique=len(models), warnings=warnings)
        if cmd in ("scan", "sync"):
            from .providers import download, inventory

            if args.all and args.id:
                raise ValueError("Choose one provider with --id")
            result = {}
            for provider in PROVIDERS if args.all else [args.provider]:
                try:
                    if args.key_files:
                        load_keys(provider)
                    items = inventory(provider, ids=args.id, days=args.days)
                    result[provider] = sync(
                        db, home, items, download, dry=cmd == "scan", limit=args.limit
                    )
                except (OSError, ValueError) as e:
                    result[provider] = {"error": str(e)}
                if cmd == "sync" and not args.id:
                    stats = result[provider]
                    if "error" in stats:
                        stats = {"error": True}
                    db.execute(
                        "INSERT OR REPLACE INTO last_sync VALUES (?,strftime('%Y-%m-%dT%H:%M:%SZ','now'),?)",
                        (provider, json.dumps(stats)),
                    )
            return result
        if cmd == "preflight":
            data = sys.stdin.buffer.readline(65537)
            if len(data) > 65536:
                raise ValueError("Request too large")
            return preflight(rows(db), json.loads(data))
        if cmd == "lookup":
            if args.path:
                key = digest(args.path)
                matches = [m for m in rows(db) if m["sha256"] == key]
            else:
                matches = [
                    m
                    for m in rows(db)
                    if any(
                        s.get("provider") == args.provider and s.get("id") == args.id
                        for s in m["sources"]
                    )
                ]
            return dict(available=any(m["paths"] for m in matches), models=matches)
        if cmd == "jobs":
            return jobs(db)
        if cmd == "verify":
            failures = [
                r["path"]
                for r in db.execute("SELECT * FROM locations")
                if not valid(r, True)
            ]
            missing = [m["sha256"] for m in rows(db) if not m["paths"]]
            return dict(
                issues=failures, unavailable=missing, ok=not failures and not missing
            )
        models = rows(db)
        if cmd == "search":
            return search(models, args.query)
        if cmd == "inventory":
            paths = sum(len(m["paths"]) for m in models)
            return dict(
                unique=len(models),
                locations=paths,
                archived=sum(
                    any(Path(p).is_relative_to(home / "objects") for p in m["paths"])
                    for m in models
                ),
                last_sync=last_sync(db),
                duplicates=sum(max(0, len(m["paths"]) - 1) for m in models),
                missing=sum(not m["paths"] for m in models),
                bytes=sum(m["bytes"] for m in models),
                jobs=db.execute("SELECT count(*) FROM jobs").fetchone()[0],
                **({"models": models} if args.details else {}),
            )
        if cmd == "graph":
            if args.connect:
                world = args.connect.expanduser().resolve()
                sources = json.loads((world / "sources.json").read_text())
                universe = json.loads((world / "graph.json").read_text())
                ids = {node["id"] for node in universe["nodes"]}
                games = [
                    (Path(root), "game." + name)
                    for name, root in sources.items()
                    if "game." + name in ids
                ]
                for m in models:
                    for tag in m["tags"]:
                        if tag.startswith("character:character.") or tag.startswith(
                            "game:game."
                        ):
                            if tag.split(":", 1)[1] not in ids:
                                raise ValueError("Unknown Universe ID in " + tag)
                    for folder, name in games:
                        if any(Path(p).is_relative_to(folder) for p in m["paths"]):
                            m["tags"].append("game:" + name)
                    m["tags"] = sorted(set(m["tags"]))
            doc = graph(models)
            write(home / "vault.json", doc)
            return dict(
                path=str(home / "vault.json"),
                nodes=len(doc["nodes"]),
                edges=len(doc["edges"]),
            )
        if cmd == "archive":
            count = 0
            for m in models:
                if not m["paths"]:
                    continue
                count += archive(db, home, m)
                db.commit()
            return dict(copied=count)
        if cmd == "tag":
            matches = [m for m in models if m["sha256"].startswith(args.digest)]
            if len(matches) != 1 or len(args.digest) < 8:
                raise ValueError(
                    "Supply a unique SHA-256 prefix of at least eight digits"
                )
            model = matches[0]
            tags = set(model["tags"])
            for tag in args.tags:
                if not re.fullmatch(r"[\w:.-]{1,128}", tag):
                    raise ValueError("Invalid tag")
                if args.remove:
                    tags.discard(tag)
                else:
                    tags.add(tag)
            db.execute(
                "UPDATE models SET tags=? WHERE sha256=?",
                (json.dumps(sorted(tags)), model["sha256"]),
            )
            return dict(sha256=model["sha256"], tags=sorted(tags))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(
        description="Private asset vault · search before generating"
    )
    subs = parser.add_subparsers(dest="cmd", required=True)
    for cmd in [
        "index",
        "studio",
        "preflight",
        "inventory",
        "lookup",
        "search",
        "verify",
        "archive",
        "graph",
        "tag",
        "scan",
        "sync",
        "jobs",
        "serve",
    ]:
        sub = subs.add_parser(cmd)
        sub.add_argument(
            "--home", type=Path, default=Path(os.environ.get("BGF_VAULT_HOME", DEFAULT))
        )
        if cmd == "index":
            sub.add_argument("roots", nargs="*", type=Path)
        elif cmd == "lookup":
            sub.add_argument("--path", type=Path)
            sub.add_argument("--provider", choices=PROVIDERS)
            sub.add_argument("--id")
        elif cmd == "graph":
            sub.add_argument(
                "--connect",
                type=Path,
                help="Resolve game folders against a Universe home",
            )
        elif cmd == "search":
            sub.add_argument("query")
        elif cmd == "tag":
            sub.add_argument("digest")
            sub.add_argument("tags", nargs="+")
            sub.add_argument("--remove", action="store_true")
        elif cmd == "inventory":
            sub.add_argument("--details", action="store_true")
        elif cmd == "serve":
            sub.add_argument("--port", type=int, default=8423)
        elif cmd in ("scan", "sync"):
            group = sub.add_mutually_exclusive_group(required=True)
            group.add_argument("--provider", choices=PROVIDERS)
            group.add_argument("--all", action="store_true")
            sub.add_argument(
                "--key-files",
                action="store_true",
                help="Read owner-only provider key files",
            )
            sub.add_argument("--id", action="append", default=[])
            sub.add_argument("--days", type=int, default=31)
            if cmd == "sync":
                sub.add_argument(
                    "--limit", type=int, help="Maximum new transfers per provider"
                )
            else:
                sub.set_defaults(limit=None)
    args = parser.parse_args()
    if args.cmd == "lookup" and not (
        (args.path and not args.id and not args.provider)
        or (not args.path and args.id and args.provider)
    ):
        parser.error("Use --path FILE or --provider NAME --id TASK")
    if args.cmd == "sync" and args.limit is not None and args.limit < 0:
        parser.error("Expected a non-negative transfer limit")
    try:
        result = run(args)
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(f"vault: {exc}")
    if result is not None:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if args.cmd in ("scan", "sync") and any(
            r.get("error") or r.get("failed") for r in result.values()
        ):
            sys.exit(1)
        if args.cmd == "preflight" and result["matches"]:
            sys.exit(3)
        if args.cmd == "verify" and not result["ok"]:
            sys.exit(1)
