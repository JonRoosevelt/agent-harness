import builtins
import glob
import os
import sys

try:
    import readline
except ImportError:
    readline = None


class Quit(Exception):
    pass


class Back(Exception):
    pass


def path_completer(home):
    def complete(text, state):
        if text == "~":
            hits = ["~/"]
        else:
            expanded = home + text[1:] if text.startswith("~") else text
            hits = []
            for found in sorted(glob.glob(glob.escape(expanded) + "*")):
                shown = "~" + found[len(home):] if text.startswith("~") and found.startswith(home) else found
                hits.append(shown + "/" if os.path.isdir(found) else shown)
        return hits[state] if state < len(hits) else None

    return complete


class Prompt:

    def __init__(self, interactive, input_fn=input, out=print, home=None):
        self.interactive = interactive
        self._input = input_fn
        self._out = out
        self.home = home or os.path.expanduser("~")
        self.say = self._say if interactive else (lambda *_a, **_k: None)
        self.back_ok = False
        self.before = None
        self.asked = 0
        self.log_path = None
        self._editing = bool(readline and interactive and input_fn is builtins.input and sys.stdin.isatty())
        if self._editing:
            readline.set_completer_delims(" \t\n,")
            readline.parse_and_bind("bind ^I rl_complete" if "libedit" in (readline.__doc__ or "") else "tab: complete")

    def start_log(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.close(os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600))
        self.log_path = path

    def _log(self, line):
        if self.log_path:
            with open(self.log_path, "a") as f:
                f.write(line + "\n")

    def _say(self, text="", **_):
        self._log(str(text))
        self._out(text)

    def _line(self, question, path):
        if self._editing:
            readline.set_completer(path_completer(self.home) if path else None)
        return self._input(question)

    def _confirm_quit(self):
        saved = "Your answers so far are saved." if self.before else "Nothing has been written yet."
        try:
            answer = self._input(f"\nQuit setup? {saved} [y/N]: ")
        except (KeyboardInterrupt, EOFError):
            return True
        return answer.strip().lower() in ("y", "yes")

    def _read(self, question, path=False, allow_back=True):
        if self.before:
            self.before()
        self._log(f"? {question}")
        while True:
            try:
                answer = self._line(question, path)
            except (KeyboardInterrupt, EOFError):
                print()
                if self._confirm_quit():
                    raise Quit() from None
                continue
            break
        if not sys.stdin.isatty():
            print(answer)
        answer = answer.strip()
        self._log(f"> {answer}")
        if self.back_ok and allow_back and answer.lower() in ("back", "<"):
            raise Back()
        self.asked += 1
        return answer

    def ask(self, question):
        return self._read(question, allow_back=False)

    def text(self, question, default="", path=False):
        if not self.interactive:
            return default
        shown = f" [{default}]" if default else ""
        return self._read(f"{question}{shown}: ", path) or default

    def yesno(self, question, default):
        if not self.interactive:
            return default
        while True:
            hint = "Y/n" if default else "y/N"
            answer = self._read(f"{question} [{hint}]: ").lower()
            if not answer:
                return default
            if answer in ("y", "yes"):
                return True
            if answer in ("n", "no"):
                return False

    def choice(self, question, options, default):
        if not self.interactive:
            return default
        keys = list(options)
        self.say(question)
        for i, key in enumerate(keys, 1):
            self.say(f"  {i}) {options[key]}" + ("  (recommended)" if key == default else ""))
        while True:
            answer = self._read(f"Choose 1-{len(keys)} [{keys.index(default) + 1}]: ")
            if not answer:
                return default
            if answer in keys:
                return answer
            if answer.isdigit() and 1 <= int(answer) <= len(keys):
                return keys[int(answer) - 1]

    def multi(self, question, options, defaults):
        if not self.interactive:
            return list(defaults)
        keys = list(options)
        self.say(question)
        for i, key in enumerate(keys, 1):
            self.say(f"  {i}) {options[key]}" + ("  (recommended)" if key in defaults else ""))
        default_text = ",".join(str(keys.index(k) + 1) for k in defaults if k in keys) or "none"
        while True:
            answer = self._read(f"Choose numbers, comma-separated, or 'none' [{default_text}]: ")
            if not answer:
                return list(defaults)
            if answer.lower() == "none":
                return []
            picked, ok = [], True
            for part in (p.strip() for p in answer.split(",") if p.strip()):
                key = keys[int(part) - 1] if part.isdigit() and 1 <= int(part) <= len(keys) else part
                if key in keys:
                    picked.append(key)
                else:
                    ok = False
            if ok:
                return picked

    def words(self, question, default, path=False):
        if not self.interactive:
            return list(default)
        answer = self._read(f"{question} (comma-separated, 'none' clears) [{', '.join(default)}]: ", path)
        if not answer:
            return list(default)
        return [] if answer.lower() == "none" else [p.strip() for p in answer.split(",") if p.strip()]
