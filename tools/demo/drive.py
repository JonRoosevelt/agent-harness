import os
import sys
import time

import pexpect
import pyte

import render

COLS, ROWS = 110, 32
UP, DOWN, ENTER, SPACE, KILL_LINE = b"\x1b[A", b"\x1b[B", b"\r", b" ", b"\x15"
CAPTION = "agent-harness setup"


class Session:
    def __init__(self, cmd):
        self.screen = pyte.HistoryScreen(COLS, ROWS, history=5000)
        self.stream = pyte.ByteStream(self.screen)
        self.child = pexpect.spawn(cmd[0], cmd[1:], dimensions=(ROWS, COLS), timeout=1)
        self.screen.write_process_input = lambda data: self.child.send(data.encode())

    def pump(self, quiet=0.4, limit=60):
        end, last = time.time() + limit, time.time()
        while time.time() < end and time.time() - last < quiet:
            try:
                self.stream.feed(self.child.read_nonblocking(65536, timeout=0.1))
                last = time.time()
            except pexpect.TIMEOUT:
                pass
            except pexpect.EOF:
                return False
        return True

    def text(self):
        return "\n".join(self.screen.display)

    def wait(self, needle, limit=60):
        end = time.time() + limit
        while time.time() < end:
            self.pump(0.3, 5)
            if needle in self.text():
                self.pump(0.5, 5)
                return
        sys.exit(f"timed out waiting for {needle!r}; screen:\n{self.text()}")

    def keys(self, *seq):
        for k in seq:
            self.child.send(k)
            self.pump(0.15, 5)

    def type(self, text):
        for c in text:
            self.child.send(c.encode())
            time.sleep(0.03)
        self.pump(0.3, 5)

    def lines(self):
        top = [self.screen.history.top[i] for i in range(len(self.screen.history.top))]
        screen = [self.screen.buffer[y] for y in range(ROWS)]
        rows = [[line[x] for x in range(COLS)] for line in top + screen]
        return rows

    def shot(self, name, out, start=None, end=None):
        rows = self.lines()
        texts = ["".join(c.data for c in r).rstrip() for r in rows]
        while texts and not texts[-1]:
            texts.pop()
        first = max((i for i, t in enumerate(texts) if start and t.startswith(start)), default=0)
        last = next((i for i in range(first, len(texts)) if end and texts[i].startswith(end)), len(texts) - 1)
        rows, texts = rows[first:last + 1], texts[first:last + 1]
        with open(os.path.join(out, name + ".txt"), "w") as f:
            f.write("\n".join(texts) + "\n")
        with open(os.path.join(out, name + ".html"), "w") as f:
            f.write(render.page(rows, COLS, CAPTION))


def answer(s, prompt, *seq, text=None):
    s.wait(prompt)
    if text is not None:
        s.type(text)
    s.keys(*seq)


def main(out):
    s = Session(["agent-harness", "setup"])
    answer(s, "Start from", ENTER)
    s.wait("Which harnesses")
    s.keys(*([DOWN, SPACE] * 5))
    s.shot("01-harnesses", out, start="? Start from")
    s.keys(ENTER)
    answer(s, "Which language", ENTER)
    answer(s, "Language for text other people read", ENTER)
    s.wait("How should replies sound")
    s.keys(DOWN, DOWN)
    s.shot("02-voice", out, start="[3/11] voice")
    s.keys(ENTER)
    for prompt in ("Allow headings", "Allow tables", "Allow closing offers", "End multi-step runs", "Report headings"):
        answer(s, prompt, ENTER)
    answer(s, "Simplest-solution mode", UP, ENTER)
    answer(s, "Comment policy", ENTER)
    answer(s, "Commit and push policy", DOWN, ENTER)
    answer(s, "Workflow names", ENTER, text="release, deploy")
    answer(s, "Keep them?", ENTER)
    answer(s, "Add a rule", ENTER)
    answer(s, "Folders holding your git checkouts", ENTER, text="~/code")
    answer(s, "Add a skill", ENTER)
    answer(s, "Install the two maintenance skills", ENTER)
    answer(s, "Add a plugin", ENTER)
    answer(s, "Repos that must NOT", ENTER)
    answer(s, "Where does agent memory live", ENTER)
    answer(s, "Cursor session hook", ENTER)
    answer(s, "Do you run a bot", UP, ENTER)
    answer(s, "Path to the bot", ENTER, text="~/bots/my-bot")
    s.wait("What do you call the bot")
    s.keys(KILL_LINE)
    s.type("my-bot")
    s.keys(ENTER)
    answer(s, "Which exceptions apply", ENTER)
    answer(s, "Folder for export zips", ENTER)
    answer(s, "Include secrets", ENTER)
    answer(s, "Extra secret files", ENTER)
    s.wait("Write the profile?")
    s.shot("03-summary", out, start="Summary:")
    s.keys(ENTER)
    s.wait("Manual steps left", limit=180)
    s.pump(1.0, 20)
    s.shot("04-apply-check", out, start="new     ~/.claude/settings.json", end="All checks passed.")
    with open(os.path.join(out, "session.txt"), "w") as f:
        f.write("\n".join("".join(c.data for c in r).rstrip() for r in s.lines()) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
