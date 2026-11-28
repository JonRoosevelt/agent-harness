import sys


class Prompt:

    def __init__(self, interactive, input_fn=input, out=print):
        self.interactive = interactive
        self._input = input_fn
        self.say = out if interactive else (lambda *_a, **_k: None)

    def _read(self, question):
        try:
            answer = self._input(question)
        except EOFError as e:
            raise SystemExit("input ended before setup finished; nothing was written") from e
        if not sys.stdin.isatty():
            print(answer)
        return answer.strip()

    def text(self, question, default=""):
        if not self.interactive:
            return default
        shown = f" [{default}]" if default else ""
        return self._read(f"{question}{shown}: ") or default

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

    def words(self, question, default):
        if not self.interactive:
            return list(default)
        answer = self._read(f"{question} (comma-separated, 'none' clears) [{', '.join(default)}]: ")
        if not answer:
            return list(default)
        return [] if answer.lower() == "none" else [p.strip() for p in answer.split(",") if p.strip()]
