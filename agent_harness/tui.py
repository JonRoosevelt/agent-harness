import importlib.util

BACK = object()
BACK_TITLE = "← back"
BASE_STYLE = [("qmark", "fg:#5f819d"), ("question", "bold"), ("answer", "fg:#FF9D00 bold"), ("pointer", "fg:#FF9D00 bold"),
              ("highlighted", "fg:#FF9D00 bold")]


def importable():
    return importlib.util.find_spec("questionary") is not None


def wanted(plain, env, stdin, stdout, has_questionary=importable):
    if plain or env.get("NO_COLOR") or env.get("TERM", "dumb") in ("", "dumb"):
        return False
    if not (stdin.isatty() and stdout.isatty()):
        return False
    return has_questionary()


class Tui:
    """questionary backend of Prompt: arrow-key selects, checkbox lists, completing text fields."""

    def __init__(self):
        import questionary
        from prompt_toolkit.completion import Completer, PathCompleter
        from prompt_toolkit.document import Document

        class CommaPath(Completer):
            def __init__(self):
                self.paths = PathCompleter(expanduser=True)

            def get_completions(self, document, event):
                before = document.text_before_cursor
                segment = before[before.rfind(",") + 1:].lstrip()
                yield from self.paths.get_completions(Document(segment), event)

        self.q = questionary
        # prompt_toolkit reverses class:selected: that would pin the default row (select) and every ticked row (checkbox) in reverse video
        self.select_style = questionary.Style(BASE_STYLE + [("selected", "noreverse")])
        self.checkbox_style = questionary.Style(BASE_STYLE + [("selected", "noreverse fg:#a6e3a1")])
        self.completer = CommaPath()

    def _run(self, message, question):
        return question.unsafe_ask()

    def select(self, message, options, default, back):
        choices = [self.q.Choice(label, value=key) for key, label in options.items()]
        hint = f"(arrows, Enter; recommended: {options[default]})" if default in options else "(arrows, Enter)"
        if back:
            choices.append(self.q.Choice(BACK_TITLE, value=BACK))
        return self._run(message, self.q.select(message, choices=choices, default=default, instruction=hint, style=self.select_style))

    def checkbox(self, message, options, defaults, back):
        choices = [self.q.Choice(label, value=key, checked=key in defaults)
                   for key, label in options.items()]
        if back:
            choices.append(self.q.Choice(BACK_TITLE, value=BACK))
        picked = self._run(message, self.q.checkbox(message, choices=choices, instruction="(arrows, Space ticks, Enter confirms; recommended ones start ticked)", style=self.checkbox_style))
        return BACK if BACK in picked else picked

    def text(self, message, default, path, back):
        if path:
            return self._run(message, self.q.path(message, default=default, completer=self.completer))
        return self._run(message, self.q.text(message, default=default, instruction="(type back to go back)" if back else None))

    def confirm_quit(self, message):
        try:
            return self._run(message, self.q.confirm(message, default=False))
        except (KeyboardInterrupt, EOFError):
            return True
