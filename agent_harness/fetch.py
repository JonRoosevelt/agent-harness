import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass

TIMEOUT = 60
GITHUB_HTTPS = re.compile(r"^https?://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/(?:tree|blob)/([^/]+)/?(.*))?/?$")
GITHUB_SSH = re.compile(r"^git@github\.com:([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")
SHORT = re.compile(r"^([\w.-]+)/([\w.-]+)((?:/[\w.@+-]+)*)$")


class FetchError(Exception):
    pass


@dataclass(frozen=True)
class Remote:
    repo: str
    url: str = ""
    subpath: str = ""
    ref: str = ""

    @property
    def spec(self):
        return f"{self.repo}/{self.subpath}" if self.subpath else self.repo


@dataclass
class Checkout:
    root: str
    sha: str


def parse_remote(text):
    text = text.strip()
    m = GITHUB_HTTPS.match(text)
    if m:
        return Remote(f"{m.group(1)}/{m.group(2)}", subpath=(m.group(4) or "").strip("/"), ref=m.group(3) or "")
    m = GITHUB_SSH.match(text)
    if m:
        return Remote(f"{m.group(1)}/{m.group(2)}")
    if re.match(r"^(?:https?|ssh|git)://", text) or re.match(r"^[\w.-]+@[\w.-]+:", text):
        tail = re.split(r"[:/]", text.removesuffix("/").removesuffix(".git"))[-2:]
        if len(tail) == 2 and all(tail):
            return Remote("/".join(tail), url=text)
        return None
    if text.startswith((".", "/", "~")):
        return None
    m = SHORT.match(text)
    if not m:
        return None
    rest = m.group(3).strip("/")
    return Remote(f"{m.group(1)}/{m.group(2)}", subpath=rest)


def _http(url, accept=None):
    headers = {"User-Agent": "agent-harness"}
    if accept:
        headers["Accept"] = accept
    token = os.environ.get("GITHUB_TOKEN")
    if token and "github.com" in url:
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=TIMEOUT)


def _safe_extract(data, dest):
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            parts = member.name.split("/")[1:]
            if not parts or any(p in ("", "..") for p in parts) or os.path.isabs(member.name):
                continue
            target = os.path.join(dest, *parts)
            if member.isdir():
                os.makedirs(target, exist_ok=True)
            elif member.isfile():
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with tar.extractfile(member) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                os.chmod(target, 0o755 if member.mode & 0o100 else 0o644)


def _git(*args, cwd=None):
    try:
        out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True, timeout=300)
    except FileNotFoundError as e:
        raise FetchError("git is not installed") from e
    except subprocess.CalledProcessError as e:
        raise FetchError(f"git {args[0]} failed: {e.stderr.strip()[:200]}") from e
    except subprocess.TimeoutExpired as e:
        raise FetchError(f"git {args[0]} timed out") from e
    return out.stdout.strip()


class GitFetcher:
    """Fetches one commit of a repository: the GitHub tarball when possible, `git` otherwise (private repos, other hosts)."""

    def __init__(self):
        self._tmp = []
        self._cache = {}

    def close(self):
        for path in self._tmp:
            shutil.rmtree(path, ignore_errors=True)
        self._tmp, self._cache = [], {}

    def _new_dir(self):
        path = tempfile.mkdtemp(prefix="agent-harness-")
        self._tmp.append(path)
        return path

    def _tarball(self, repo, sha, ref):
        if not sha:
            try:
                with _http(f"https://api.github.com/repos/{repo}/commits/{ref or 'HEAD'}", "application/vnd.github.sha") as r:
                    sha = r.read().decode().strip()
            except (urllib.error.URLError, OSError) as e:
                raise FetchError(f"cannot resolve {repo}: {e}") from e
        try:
            with _http(f"https://codeload.github.com/{repo}/tar.gz/{sha}") as r:
                data = r.read()
            root = self._new_dir()
            _safe_extract(data, root)
        except (urllib.error.URLError, OSError, tarfile.TarError) as e:
            raise FetchError(f"cannot download {repo}@{sha[:7]}: {e}") from e
        return Checkout(root, sha)

    def _clone(self, url, sha, ref):
        root = self._new_dir()
        if sha:
            _git("init", "-q", root)
            _git("fetch", "-q", "--depth", "1", url, sha, cwd=root)
            _git("checkout", "-q", "FETCH_HEAD", cwd=root)
        else:
            args = ["clone", "-q", "--depth", "1"] + (["--branch", ref] if ref else []) + [url, root]
            _git(*args)
        return Checkout(root, _git("rev-parse", "HEAD", cwd=root))

    def checkout(self, remote, sha=""):
        key = (remote.repo, remote.url, sha or remote.ref)
        if key in self._cache:
            return self._cache[key]
        errors = []
        result = None
        if not remote.url:
            try:
                result = self._tarball(remote.repo, sha, remote.ref)
            except FetchError as e:
                errors.append(str(e))
        if result is None:
            try:
                result = self._clone(remote.url or f"https://github.com/{remote.repo}.git", sha, remote.ref)
            except FetchError as e:
                errors.append(str(e))
        if result is None:
            raise FetchError("; ".join(errors))
        self._cache[key] = result
        return result
