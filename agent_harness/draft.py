import json
import os

VERSION = 1


def path_for(profile_dir):
    return profile_dir.rstrip("/") + ".setup-draft.json"


def save(path, answers, index, history, suggested):
    data = {"version": VERSION, "answers": answers, "index": index, "history": history, "suggested": suggested}
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def load(path):
    try:
        with open(path) as f:
            data = json.load(f)
        if data["version"] != VERSION or not isinstance(data["answers"], dict):
            return None
        data["index"], data["history"] = int(data["index"]), [int(i) for i in data["history"]]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return data


def delete(path):
    if os.path.exists(path):
        os.remove(path)
