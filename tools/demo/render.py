import html

THEME = {
    "bg": "#1e1e2e", "fg": "#cdd6f4", "backdrop": "#11111b",
    "black": "#45475a", "red": "#f38ba8", "green": "#a6e3a1", "yellow": "#f9e2af",
    "blue": "#89b4fa", "magenta": "#f5c2e7", "cyan": "#94e2d5", "white": "#bac2de",
}
FONT_PX, LINE_PX, CHAR_EM = 15, 21, 0.602
PAD, BAR_PX, MARGIN = 18, 38, 36


def color(name, default):
    if name == "default":
        return default
    bright = name.startswith("bright")
    base = {"brown": "yellow"}.get(name[6:] if bright else name, name[6:] if bright else name)
    if base in THEME:
        return THEME[base]
    if len(name) == 6:
        return "#" + name
    return default


def cell_style(ch):
    fg, bg = color(ch.fg, THEME["fg"]), color(ch.bg, THEME["bg"])
    if ch.reverse:
        fg, bg = bg, fg
    css = f"color:{fg};"
    if bg != THEME["bg"]:
        css += f"background:{bg};"
    if ch.bold:
        css += "font-weight:700;"
    if ch.underscore:
        css += "text-decoration:underline;"
    return css


def row_html(cells):
    out, run, style = [], [], None
    for ch in cells:
        s = cell_style(ch)
        if s != style and run:
            out.append(f'<span style="{style}">{html.escape("".join(run))}</span>')
            run = []
        style = s
        run.append(ch.data or " ")
    if run:
        out.append(f'<span style="{style}">{html.escape("".join(run))}</span>')
    return "".join(out)


def page(rows, cols, title):
    width = round(cols * FONT_PX * CHAR_EM + 2 * PAD) + 2 * MARGIN
    height = len(rows) * LINE_PX + 2 * PAD + BAR_PX + 2 * MARGIN
    body = "\n".join(row_html(r) for r in rows)
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<meta name="demo-size" content="{width},{height}">
<style>
html,body{{margin:0;background:{THEME['backdrop']}}}
.stage{{width:{width}px;height:{height}px;box-sizing:border-box;padding:{MARGIN}px;background:{THEME['backdrop']}}}
.win{{background:{THEME['bg']};border:1px solid #313244;border-radius:10px;overflow:hidden}}
.bar{{height:{BAR_PX}px;display:flex;align-items:center;gap:8px;padding:0 14px;background:#181825;border-bottom:1px solid #313244;
font:13px -apple-system,Helvetica,Arial,sans-serif;color:#6c7086}}
.bar i{{width:12px;height:12px;border-radius:50%;display:inline-block}}
.bar span{{margin:0 auto;transform:translateX(-30px)}}
pre{{margin:0;padding:{PAD}px;font:{FONT_PX}px/{LINE_PX}px Menlo,"SF Mono","DejaVu Sans Mono",Consolas,monospace;color:{THEME['fg']};white-space:pre}}
</style></head>
<body><div class="stage"><div class="win">
<div class="bar"><i style="background:#f38ba8"></i><i style="background:#f9e2af"></i><i style="background:#a6e3a1"></i><span>{html.escape(title)}</span></div>
<pre>{body}</pre></div></div></body></html>
"""
