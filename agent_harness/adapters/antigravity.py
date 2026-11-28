import glob
import os


def apply(p, env):
    lk = env.lk
    cfg = os.path.join(env.home, ".gemini", "config")
    rules = os.path.join(cfg, "rules")

    if p.instructions:
        lk.link(p.instructions, os.path.join(rules, "agents.md"))
    for f in p.rules:
        stem = os.path.splitext(os.path.basename(f))[0]
        lk.link(f, os.path.join(rules, stem + ".md"))
    lk.link(os.path.join(env.hub, "skills"), os.path.join(cfg, "skills"))

    # T3 runs Antigravity from its own config root and mirrors only skills/ into it.
    pattern = os.path.join(env.home, ".t3", "userdata", "providers", "antigravity", "*", "config")
    for t3_cfg in sorted(glob.glob(pattern)):
        if os.path.isdir(t3_cfg):
            lk.link(rules, os.path.join(t3_cfg, "rules"))


def manual_steps(p, env):
    return ["Antigravity: sign in again."]
