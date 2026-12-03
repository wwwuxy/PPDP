#!/usr/bin/env python3
"""Download pinned HF models with resumable HTTP ranges and verified publication.

No Xet client or repository Python code is used. LFS SHA256 values come from
the pinned official API. Ordinary files use the API's Git blob SHA1, followed
by a SHA256 check of the staged file. Credentials and signed URLs are never
included in progress messages or error summaries.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import time
from urllib.parse import quote, urlparse
import uuid

import requests


DEFAULT_REVISIONS = {
    "Qwen/Qwen3-0.6B": "c1899de289a04d12100db370d81485cdf75e47ca",
    "google/gemma-3-1b-it": "dcc83ea841ab6100d6b47a070329e1ba4cf78752",
    "microsoft/Phi-4-mini-instruct": "cfbefacb99257ffa30c83adab238a50856ac3083",
}
CHUNK_SIZE = 8 * 1024 * 1024
SUFFIXES = (".json", ".safetensors", ".model", ".tiktoken", ".txt", ".jinja")
TIMEOUT = (15, 60)


class DownloadError(RuntimeError):
    """An intentionally sanitized error, safe for background process logs."""

    def __init__(self, kind, filename, status=None):
        safe_name = filename if re.fullmatch(r"[A-Za-z0-9_./-]{1,240}", filename) else "invalid-file"
        self.status = status
        super().__init__(f"{kind} {safe_name}" + (f" HTTP {status}" if status else ""))


def resolve_token():
    """Preserve HF_TOKEN priority; never replace it with an older cached login."""
    if os.environ.get("HF_TOKEN", "").strip():
        return os.environ["HF_TOKEN"].strip()
    hf_home = Path(os.environ.get("HF_HOME", Path.home() / ".cache/huggingface"))
    path = Path(os.environ.get("HF_TOKEN_PATH", hf_home / "token"))
    return path.read_text().strip() if path.exists() else None


def _headers(url, token):
    headers = {"Accept-Encoding": "identity", "User-Agent": "DFPVU-review-models/1.0"}
    parsed = urlparse(url)
    if token and parsed.scheme == "https" and parsed.hostname == "huggingface.co" and parsed.port in (None, 443):
        headers["Authorization"] = "Bearer " + token
    # requests automatically removes Authorization on redirects to other hosts.
    return headers


def _validate(repo, revision, filename):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise DownloadError("InvalidRepository", filename)
    if not re.fullmatch(r"[a-fA-F0-9]{40}", revision):
        raise DownloadError("UnpinnedRevision", filename)
    parts = PurePosixPath(filename).parts
    if not parts or any(p in (".", "..") or not re.fullmatch(r"[A-Za-z0-9_.-]+", p) for p in parts):
        raise DownloadError("InvalidFilename", filename)
    if filename.startswith("/") or "\\" in filename:
        raise DownloadError("InvalidFilename", filename)


def _file_url(endpoint, repo, revision, filename):
    return f"{endpoint.rstrip('/')}/{repo}/resolve/{revision}/{quote(filename, safe='/')}"


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for data in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(data)
    return digest.hexdigest()


def _atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    try:
        with temp.open("wb") as target:
            target.write(data)
            target.flush()
            os.fsync(target.fileno())
        if _sha256(temp) != hashlib.sha256(data).hexdigest():
            raise DownloadError("HashMismatch", path.name)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _fetch_bytes(url, token, filename, limit, attempts):
    for attempt in range(attempts):
        try:
            with requests.get(url, headers=_headers(url, token), stream=True, timeout=TIMEOUT) as response:
                if response.status_code != 200:
                    raise DownloadError("HTTPError", filename, response.status_code)
                data = bytearray()
                for block in response.iter_content(65536):
                    data.extend(block)
                    if len(data) > limit:
                        raise DownloadError("SizeMismatch", filename)
                return bytes(data)
        except (requests.RequestException, DownloadError) as error:
            retryable = not isinstance(error, DownloadError) or error.status in (408, 429, 500, 502, 503, 504)
            if not retryable or attempt + 1 == attempts:
                if isinstance(error, DownloadError):
                    raise error from None
                raise DownloadError(type(error).__name__, filename) from None
            time.sleep(min(2 ** attempt, 8))


def download_file(repo, revision, filename, size, sha256, output, *, workers=16,
                  chunk_size=CHUNK_SIZE, token=None, endpoint="https://huggingface.co",
                  attempts=4, verbose=False):
    """Fetch one SHA256-pinned file; publish only after validating all bytes."""
    _validate(repo, revision, filename)
    if size < 0 or min(workers, chunk_size, attempts) < 1 or not re.fullmatch(r"[a-f0-9]{64}", sha256):
        raise DownloadError("InvalidMetadata", filename)
    output = Path(output).resolve()
    destination = output / filename
    if not destination.resolve().is_relative_to(output):
        raise DownloadError("InvalidFilename", filename)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file() and destination.stat().st_size == size and _sha256(destination) == sha256:
        return destination
    identity = dict(repo=repo, revision=revision, filename=filename, size=size,
                    sha256=sha256, chunk_size=chunk_size)
    identity_bytes = json.dumps(identity, sort_keys=True).encode()
    part_dir = output / ".download_parts" / hashlib.sha256(identity_bytes).hexdigest()
    part_dir.mkdir(parents=True, exist_ok=True)
    manifest = part_dir / "manifest.json"
    if manifest.exists():
        try:
            matches = json.loads(manifest.read_text()) == identity
        except (OSError, ValueError):
            matches = False
        if not matches:
            raise DownloadError("ManifestMismatch", filename)
    else:
        # A missing manifest cannot authorize reuse of any pre-existing chunks.
        for old in part_dir.glob("*.part"):
            old.unlink()
        _atomic_bytes(manifest, identity_bytes)
    url = _file_url(endpoint, repo, revision, filename)
    count = (size + chunk_size - 1) // chunk_size

    def fetch(index):
        start = index * chunk_size
        end = min(size, start + chunk_size) - 1
        expected = end - start + 1
        part = part_dir / f"{index:06d}.part"
        if part.is_file() and part.stat().st_size == expected:
            return part
        headers = _headers(url, token)
        headers["Range"] = f"bytes={start}-{end}"
        for attempt in range(attempts):
            temp = part.with_name(part.name + ".tmp-" + uuid.uuid4().hex)
            try:
                with requests.get(url, headers=headers, stream=True, timeout=TIMEOUT) as response:
                    if response.status_code >= 400:
                        raise DownloadError("HTTPError", filename, response.status_code)
                    if response.status_code != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{size}":
                        raise DownloadError("RangeMismatch", filename)
                    received = 0
                    with temp.open("wb") as target:
                        for block in response.iter_content(65536):
                            received += len(block)
                            if received > expected:
                                raise DownloadError("SizeMismatch", filename)
                            target.write(block)
                        target.flush()
                        os.fsync(target.fileno())
                    if received != expected:
                        raise DownloadError("SizeMismatch", filename)
                os.replace(temp, part)
                return part
            except (requests.RequestException, DownloadError) as error:
                retryable = not isinstance(error, DownloadError) or error.status in (408, 429, 500, 502, 503, 504)
                if not retryable or attempt + 1 == attempts:
                    if isinstance(error, DownloadError):
                        raise error from None
                    raise DownloadError(type(error).__name__, filename) from None
                time.sleep(min(2 ** attempt, 8))
            finally:
                temp.unlink(missing_ok=True)

    pool = ThreadPoolExecutor(max_workers=workers)
    futures = [pool.submit(fetch, index) for index in range(count)]
    try:
        for completed, future in enumerate(as_completed(futures), 1):
            future.result()
            if verbose:
                print("CHUNK", filename, completed, "/", count, flush=True)
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    assembled = part_dir / ("assembled.tmp-" + uuid.uuid4().hex)
    try:
        digest = hashlib.sha256()
        length = 0
        with assembled.open("wb") as target:
            for index in range(count):
                with (part_dir / f"{index:06d}.part").open("rb") as source:
                    for block in iter(lambda: source.read(1024 * 1024), b""):
                        digest.update(block)
                        length += len(block)
                        target.write(block)
            target.flush()
            os.fsync(target.fileno())
        if length != size or digest.hexdigest() != sha256:
            for part in part_dir.glob("*.part"):
                part.unlink()
            raise DownloadError("HashMismatch", filename)
        os.replace(assembled, destination)
        for part in part_dir.glob("*.part"):
            part.unlink()
    finally:
        assembled.unlink(missing_ok=True)
    return destination


def download_repository(repo, revision, output, *, workers=16, files=None, token=None,
                        endpoint="https://huggingface.co", chunk_size=CHUNK_SIZE,
                        attempts=4, verbose=False):
    _validate(repo, revision, "metadata.json")
    api_url = f"{endpoint.rstrip('/')}/api/models/{repo}/revision/{revision}?blobs=true"
    data = _fetch_bytes(api_url, token, "metadata.json", 4 * 1024 * 1024, attempts)
    try:
        metadata = json.loads(data)
        if metadata["sha"] != revision:
            raise ValueError()
        selected = [entry for entry in metadata["siblings"]
                    if entry["rfilename"].endswith(SUFFIXES)
                    and (files is None or entry["rfilename"] in files)]
        if files is not None and set(files) != {entry["rfilename"] for entry in selected}:
            raise ValueError()
        if not selected:
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise DownloadError("InvalidMetadata", "metadata.json") from None
    paths = []
    for entry in selected:
        filename, size = entry["rfilename"], entry["size"]
        _validate(repo, revision, filename)
        if entry.get("lfs"):
            path = download_file(
                repo, revision, filename, size, entry["lfs"]["sha256"], output,
                workers=workers, chunk_size=chunk_size, token=token,
                endpoint=endpoint, attempts=attempts, verbose=verbose,
            )
        else:
            # Non-LFS files have a Git blob ID, not an API-provided SHA256.
            path = Path(output) / filename
            if not path.resolve().is_relative_to(Path(output).resolve()):
                raise DownloadError("InvalidFilename", filename)
            content = path.read_bytes() if path.is_file() else None

            def valid(blob):
                return (blob is not None and len(blob) == size
                        and hashlib.sha1(f"blob {size}\0".encode() + blob).hexdigest() == entry.get("blobId"))

            if not valid(content):
                content = _fetch_bytes(_file_url(endpoint, repo, revision, filename),
                                       token, filename, min(size, 32 * 1024 * 1024), attempts)
                if not valid(content):
                    raise DownloadError("HashMismatch", filename)
                _atomic_bytes(path, content)
        paths.append(path)
        if verbose:
            print("VERIFIED", filename, flush=True)
    return paths


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", help="One repository; omit to download all three fixed defaults")
    parser.add_argument("--revision", help="Full 40-character commit; defaults are pinned")
    parser.add_argument("--output", type=Path,
                        default=Path("results/review_supplement_20261202/local/models"))
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--attempts", type=int, default=4)
    parser.add_argument("--file", action="append", help="Download only this logical file; repeatable")
    args = parser.parse_args(argv)
    if args.workers < 1 or args.attempts < 1:
        parser.error("workers and attempts must be positive")
    if args.revision and not args.repo:
        parser.error("revision requires repo")
    if args.repo and not args.revision and args.repo not in DEFAULT_REVISIONS:
        parser.error("a full pinned revision is required for this repository")
    repos = {args.repo: args.revision or DEFAULT_REVISIONS.get(args.repo)} if args.repo else DEFAULT_REVISIONS
    try:
        token = resolve_token()
        for repo, revision in repos.items():
            output = args.output if args.repo else args.output / repo.split("/")[-1]
            print("START", repo, revision, flush=True)
            download_repository(repo, revision, output, workers=args.workers,
                                attempts=args.attempts, files=args.file, token=token, verbose=True)
            print("DONE", repo, revision, flush=True)
    except DownloadError as error:
        print("ERROR", str(error), file=sys.stderr, flush=True)
        return 1
    except Exception as error:
        print("ERROR", type(error).__name__, "download", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
