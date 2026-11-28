import os


def read(path):
    with open(path) as f:
        return f.read()


def render_file(env, src, dest, mode=0o644):
    if not os.path.isfile(src):
        env.lk.record("missing", dest, f"source {src}")
        return
    env.lk.write_file(dest, env.render(read(src)), mode)
