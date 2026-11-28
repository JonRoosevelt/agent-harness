import os
from dataclasses import dataclass


@dataclass
class Action:
    status: str
    dest: str
    detail: str = ""


class Linker:
    """Creates links and lines idempotently; never overwrites a real file."""

    def __init__(self, dry_run=False):
        self.dry_run = dry_run
        self.actions = []
        self._planned_dirs = set()
        self._planned_links = set()

    def record(self, status, dest, detail=""):
        self.actions.append(Action(status, dest, detail))

    def _exists(self, path):
        if os.path.exists(path) or path in self._planned_dirs:
            return True
        return any(path == p or path.startswith(p + os.sep) for p in self._planned_links)

    def mkdir(self, path):
        if os.path.isdir(path):
            return
        if self.dry_run:
            self._planned_dirs.add(path)
        else:
            os.makedirs(path, exist_ok=True)

    def link(self, src, dest):
        src = os.path.normpath(src)
        if not self._exists(src):
            self.record("missing", dest, f"source {src}")
            return
        if os.path.lexists(dest) and not os.path.islink(dest):
            self.record("skip", dest, "real file in the way")
            return
        if os.path.islink(dest):
            current = os.path.normpath(os.path.join(os.path.dirname(dest), os.readlink(dest)))
            if current == src:
                self.record("ok", dest)
                return
            self.record("update", dest, f"-> {src}")
            if not self.dry_run:
                tmp = dest + ".agent-harness-tmp"
                os.symlink(src, tmp)
                os.replace(tmp, dest)
            return
        self.record("new", dest, f"-> {src}")
        if self.dry_run:
            self._planned_links.add(dest)
        else:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            os.symlink(src, dest)

    def ensure_line(self, path, line, prepend=False):
        text = ""
        if os.path.exists(path):
            with open(path) as f:
                text = f.read()
            if line in text.splitlines():
                self.record("ok", path)
                return
        self.record("update" if text else "new", path, f"line {line!r}")
        if self.dry_run:
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if prepend:
            new = line + "\n" + text
        else:
            new = text + ("" if not text or text.endswith("\n") else "\n") + line + "\n"
        with open(path, "w") as f:
            f.write(new)

    def remove_empty_dir(self, path):
        if os.path.islink(path) or not os.path.isdir(path) or os.listdir(path):
            return
        self.record("update", path, "removed empty directory")
        if not self.dry_run:
            os.rmdir(path)

    @property
    def failed(self):
        return any(a.status in ("skip", "missing") for a in self.actions)

    def summary(self):
        counts = {}
        for a in self.actions:
            counts[a.status] = counts.get(a.status, 0) + 1
        return counts
