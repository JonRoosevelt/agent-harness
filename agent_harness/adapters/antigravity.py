import glob
import os

from .files import render_file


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
    if p.antigravity_hooks:
        render_file(env, p.antigravity_hooks, os.path.join(cfg, "hooks.json"))

    # T3 runs Antigravity from its own config root; a real skills/ folder there belongs to T3.
    pattern = os.path.join(env.home, ".t3", "userdata", "providers", "antigravity", "*", "config")
    for t3_cfg in sorted(glob.glob(pattern)):
        if os.path.isdir(t3_cfg):
            lk.link(rules, os.path.join(t3_cfg, "rules"))
            skills = os.path.join(t3_cfg, "skills")
            if os.path.islink(skills) or not os.path.exists(skills):
                lk.link(os.path.join(cfg, "skills"), skills)


def manual_steps(p, env):
    return ["Antigravity: sign in again."]
