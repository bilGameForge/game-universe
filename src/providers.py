"""Read-only model discovery. Signed URLs belong only in the in-memory file list."""

import json
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode, urlsplit

_API = {
    "meshy": ("api.meshy.ai", "/openapi/v2"),
    "tripo": ("openapi.tripo3d.ai", "/v3"),
}
_JSON_LIMIT = 16 * 1024 * 1024
_FILE_LIMIT = 1024 * 1024 * 1024
_MODELS = {
    "glb",
    "gltf",
    "fbx",
    "obj",
    "stl",
    "usdz",
    "usd",
    "blend",
    "3mf",
    "ply",
    "dae",
    "abc",
    "usda",
    "usdc",
    "vrm",
}
_EXT = _MODELS | {
    "zip",
    "mtl",
    "bin",
    "png",
    "jpg",
    "jpeg",
    "webp",
    "gif",
    "mp4",
    "bvh",
    "hdr",
    "exr",
    "ktx2",
    "tga",
    "json",
}


class ProviderError(ValueError):
    """Safe to display. Never include bearer tokens, signed URLs or response bodies."""


class _Missing(ProviderError):
    pass


def _get(host, path, headers, sink, limit):
    """Fixed TLS port, no proxies, cookies, ambient credentials or redirects."""
    for attempt in range(3):
        conn = HTTPSConnection(host, timeout=45)
        try:
            conn.request("GET", path, headers=headers)
            with conn.getresponse() as reply:
                if reply.status in (429, 502, 503, 504) and attempt < 2:
                    delay = reply.getheader("Retry-After", "")
                    wait = (
                        int(delay)
                        if delay.isdigit() and len(delay) <= 6
                        else 2**attempt
                    )
                    if wait <= 60:
                        time.sleep(wait)
                        continue
                if reply.status == 404:
                    raise _Missing("Resource not found or unavailable for this API key")
                if reply.status != 200:
                    raise ProviderError(f"GET failed (HTTP {reply.status})")
                if reply.getheader("Content-Type", "").lower().startswith("text/html"):
                    raise ProviderError("Unexpected HTML in provider response")
                size = reply.getheader("Content-Length")
                if size is not None and (
                    not size.isdigit() or len(size) > 16 or int(size) > limit
                ):
                    raise ProviderError("Invalid or oversized response")
                total = 0
                while True:
                    chunk = reply.read(min(1024 * 1024, limit - total + 1))
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit:
                        raise ProviderError("Response exceeds size limit")
                    sink.write(chunk)
                if not total or (size is not None and total != int(size)):
                    raise ProviderError("Empty or incomplete response")
                return total
        except (OSError, HTTPException, UnicodeError):
            raise ProviderError("Provider request or file write failed") from None
        finally:
            conn.close()


def _asset(url):
    try:
        u = urlsplit(url)
        if (
            u.scheme == "https"
            and u.netloc.lower() == u.hostname
            and len(url) <= 16384
            and url.isascii()
            and not re.search(r"[\x00-\x20\x7f\\]", url)
            and (
                u.hostname == "assets.meshy.ai"
                or u.hostname.endswith((".tripo3d.ai", ".tripo3d.com"))
            )
        ):
            return u
    except (TypeError, ValueError, AttributeError):
        pass
    raise ProviderError("Untrusted or malformed asset URL")


def download(url, fileobj):
    """Write to a caller-managed temporary file. Discard partial data on error."""
    u = _asset(url)
    return _get(
        u.hostname,
        (u.path or "/") + ("?" + u.query if u.query else ""),
        {},
        fileobj,
        _FILE_LIMIT,
    )


def _api(provider, path, **params):
    from io import BytesIO

    host, prefix = _API[provider]
    name = provider.upper() + "_API_KEY"
    token = os.environ.get(name, "").strip()
    if not token:
        raise ProviderError("Set " + name + " for remote access")
    if (
        not token.isascii()
        or not token.isprintable()
        or any(ch.isspace() for ch in token)
    ):
        raise ProviderError("Malformed " + name)
    buf = BytesIO()
    _get(
        host,
        prefix + path + ("?" + urlencode(params) if params else ""),
        {"Authorization": "Bearer " + token, "Accept": "application/json"},
        buf,
        _JSON_LIMIT,
    )
    try:
        payload = json.loads(buf.getvalue())
    except (ValueError, RecursionError):
        raise ProviderError("Invalid JSON from provider") from None
    if not isinstance(payload, dict):
        raise ProviderError("Expected a JSON object")
    if provider == "tripo":
        if payload.get("code") != 0 or not isinstance(payload.get("data"), dict):
            raise ProviderError(
                "Tripo API rejected the request or returned invalid data"
            )
        return payload["data"]
    return payload


def _id(value):
    if not isinstance(value, str) or not re.fullmatch("[A-Za-z0-9_-]{1,128}", value):
        raise ProviderError("Invalid task ID")
    return value


def _date(value):
    if value is None:
        return None
    try:
        if isinstance(value, (int, float)):
            value = datetime.fromtimestamp(value / 1000, timezone.utc)
        elif isinstance(value, str):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if isinstance(value, datetime) and value.tzinfo:
            return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError, OSError):
        pass
    raise ProviderError("Invalid provider timestamp")


def _urls(obj, path=()):
    if len(path) > 10:
        raise ProviderError("Too many nested asset fields")
    if isinstance(obj, dict):
        for k, v in sorted(obj.items()):
            if re.fullmatch("[a-zA-Z0-9_-]{1,80}", k):
                yield from _urls(v, path + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _urls(v, path + (str(i),))
    elif isinstance(obj, str) and obj.startswith("https://") and path:
        yield path, obj


def _files(row):
    output = row.get("output") or {}
    inputs = row.get("input") or {}
    files, seen, warnings = [], set(), []
    for path, url in _urls({"output": output, "reference": inputs}):
        if url in seen:
            continue
        role = "-".join(path[1:] if path[0] == "output" else path)
        if path[0] == "reference" and not re.search(
            "image|photo|texture|reference|model_url", role.removeprefix("reference-")
        ):
            continue
        try:
            parsed = _asset(url)
        except ProviderError:
            warnings.append("Skipped external asset host for " + role)
            continue
        ext = parsed.path.rsplit(".", 1)[-1].lower()
        if ext not in _EXT:
            ext = next((x for x in reversed(re.split("[-_]", role)) if x in _EXT), None)
        if not ext and role in ("model_url", "model", "pbr_model", "base_model"):
            ext = "glb"
        if not ext:
            warnings.append("Unknown file format for " + role)
            continue
        seen.add(url)
        files.append(dict(url=url, role=role, ext=ext))
    # Give the principal model a stable identity across renewed signatures.
    preferred = [
        "model_urls-glb",
        "model_url",
        "model",
        "rigged_character_glb_url",
        "animation_glb_url",
        "pbr_model",
        "base_model",
    ]
    files.sort(
        key=lambda f: (
            f["role"].startswith("reference-"),
            f["ext"] != "glb",
            preferred.index(f["role"]) if f["role"] in preferred else len(preferred),
        )
    )
    formats = set()
    for f in files:
        ext = f["ext"]
        if (
            ext in _MODELS
            and ext not in formats
            and not f["role"].startswith("reference-")
        ):
            f["role"] = "model" if ext == "glb" else "model-" + ext
            formats.add(ext)
    # Distinct nested fields can collapse to the same role after joining path components.
    used = set()
    for f in files:
        base, ext = f["role"], f["ext"]
        i = 1
        while (f["role"], ext) in used:
            i += 1
            f["role"] = f"{base}-{i}"
        used.add((f["role"], ext))
    return files, warnings


def _record(provider, row):
    if not isinstance(row, dict):
        raise ProviderError("Invalid task object")
    task = _id(row.get("task_id") or row.get("id"))
    status = str(row.get("status", "unknown")).lower()
    status = {
        "success": "succeeded",
        "in_progress": "running",
        "pending": "queued",
        "canceled": "cancelled",
    }.get(status, status)
    if not re.fullmatch("[a-z_-]{1,32}", status):
        status = "unknown"
    expiry = _date(row.get("files_expire_at") or row.get("expires_at"))
    if row.get("files_expired") or (
        expiry
        and datetime.fromisoformat(expiry.replace("Z", "+00:00"))
        <= datetime.now(timezone.utc)
    ):
        status = "expired"
    params = row.get("input") or {}
    prompt = params.get("prompt", "") if isinstance(params, dict) else ""
    prompt = (
        re.sub(r"https?://\S+", "[URL]", prompt[:4000], flags=re.I)
        if isinstance(prompt, str)
        else ""
    )
    files, warnings = _files(row) if status == "succeeded" else ([], [])
    kind = str(row.get("type", "unknown"))
    if not re.fullmatch("[A-Za-z0-9_.-]{1,128}", kind):
        kind = "unknown"
    result = dict(
        provider=provider,
        id=task,
        kind=kind,
        status=status,
        created=_date(row.get("created_at")),
        expires_at=expiry,
        prompt=prompt,
        files=files,
        warnings=warnings,
    )
    model = row.get("model_version") or (
        params.get("ai_model") if isinstance(params, dict) else None
    )
    if isinstance(model, str) and re.fullmatch("[A-Za-z0-9_.-]{1,128}", model):
        result["model"] = model
    for key, value in [
        ("credits", row.get("credits_consumed", row.get("consumed_credits"))),
        ("cost", row.get("cost_amount")),
    ]:
        if value is not None:
            try:
                value = float(value)
            except (ValueError, TypeError, OverflowError):
                continue
            if math.isfinite(value) and value >= 0:
                result[key] = value
    if isinstance(row.get("currency"), str) and re.fullmatch(
        "[A-Z]{3}", row["currency"]
    ):
        result["currency"] = row["currency"]
    return result


def _detail(provider, task, summary=None):
    try:
        row = _api(provider, "/tasks/" + _id(task))
    except _Missing:
        row = dict(id=task, status="unavailable")
    if (row.get("task_id") or row.get("id")) != task:
        raise ProviderError("Unexpected task ID in provider response")
    return _record(provider, {**(summary or {}), **row})


def _history(provider, days):
    if provider == "meshy":
        for page in range(1, 256):
            response = _api(provider, "/tasks", page_num=page, page_size=100)
            if not isinstance(response.get("data"), list) or not isinstance(
                response.get("has_more"), bool
            ):
                raise ProviderError("Invalid Meshy task page")
            yield from response["data"]
            if not response["has_more"]:
                return
        raise ProviderError(
            "Meshy page limit reached. Supply older task IDs explicitly."
        )
    end = datetime.now(timezone.utc).replace(microsecond=0)
    while days > 0:
        start = end - timedelta(days=min(days, 31))
        params = dict(start_time=_date(start), end_time=_date(end), page_size=100)
        cursors = set()
        while True:
            page = _api(provider, "/account/usage/history", **params)
            if not isinstance(page.get("items"), list) or not isinstance(
                page.get("has_more"), bool
            ):
                raise ProviderError("Invalid Tripo usage page")
            yield from page["items"]
            if not page["has_more"]:
                break
            cursor = page.get("next_cursor")
            if (
                not isinstance(cursor, str)
                or not cursor
                or cursor in cursors
                or len(cursors) >= 10000
            ):
                raise ProviderError("Invalid Tripo cursor or too many pages")
            cursors.add(cursor)
            params["cursor"] = cursor
        end = start
        days -= 31


def inventory(provider, *, ids=(), days=31):
    """List visible tasks, or retrieve just the given IDs. Never create work."""
    if provider not in _API or not isinstance(days, int) or not 1 <= days <= 3650:
        raise ProviderError("Use meshy or tripo, with a 1–3650 day window")
    if ids:
        for task in dict.fromkeys(ids):
            yield _detail(provider, task)
        return
    seen = set()
    for row in _history(provider, days):
        if not isinstance(row, dict):
            raise ProviderError("Malformed task page")
        task = _id(row.get("task_id") or row.get("id"))
        if task not in seen:
            seen.add(task)
            yield (
                _detail(provider, task, row)
                if provider == "tripo"
                else _record(provider, row)
            )
