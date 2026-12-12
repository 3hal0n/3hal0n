"""Build the profile README's display art in the shalon.web.lk type system.

GitHub strips CSS and web fonts from READMEs, so every piece of display type
is set here with the portfolio's own faces (Suisse for text, Apparel italic for
accents), shaped with HarfBuzz and converted to SVG outlines. Nothing depends
on fonts being installed, and no font file ships with the repo.

Usage:
    python tools/readme-art/build.py \
        --portfolio F:/Portfolio_v2/shalon-fernando.dev \
        --fallback  path/to/InterTight-Regular.ttf

The Suisse trial has no numerals and little punctuation; those characters fall
through to Inter Tight, exactly as they do on the site.
"""

from __future__ import annotations

import argparse
import base64
import io
import re
from dataclasses import dataclass
from pathlib import Path

import cv2
import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "Assets" / "readme"

# Palette from the portfolio (src/index.css)
BLACK = "#000"
WHITE = "#fff"
GREY = "#8a8a8a"          # --sf-text-grey: 6.3:1 on black
LIGHT_GREY = "#6d6d6d"    # --sf-light-grey: 5.3:1 on white, used for light mode
HAIR_DARK = "#242424"     # --sf-dark-grey
HAIR_LIGHT = "#d9d9d9"


# ── Type ────────────────────────────────────────────────────────────────

class Face:
    def __init__(self, path: Path):
        tt = TTFont(str(path))
        tt.flavor = None
        buf = io.BytesIO()
        tt.save(buf)
        self.tt = TTFont(io.BytesIO(buf.getvalue()))
        self.font = hb.Font(hb.Face(buf.getvalue()))
        self.upm = self.tt["head"].unitsPerEm
        self.cmap = self.tt.getBestCmap()
        self.glyphs = self.tt.getGlyphSet()
        self.order = self.tt.getGlyphOrder()

    def has(self, ch: str) -> bool:
        return ch == " " or ord(ch) in self.cmap


@dataclass
class Style:
    face: str            # "sans" | "italic"
    size: float
    tracking: float = 0  # em
    fill: str = WHITE


FACES: dict[str, Face] = {}


def _segments(text: str, face: str):
    """Split text into runs the chosen face can render, falling back per char."""
    primary = FACES[face]
    runs: list[tuple[str, str]] = []
    for ch in text:
        # Apparel's hyphen is a decorative swash; ranges read better in Suisse.
        f = face if primary.has(ch) and not (face == "italic" and ch == "-") else "fallback"
        if f == "fallback" and FACES["sans"].has(ch):
            f = "sans"
        if runs and runs[-1][1] == f:
            runs[-1] = (runs[-1][0] + ch, f)
        else:
            runs.append((ch, f))
    return runs


def shape(text: str, st: Style):
    """Return ([(face, glyph_name, x, y_offset)], advance_width) in px."""
    out, x = [], 0.0
    for chunk, fname in _segments(text, st.face):
        face = FACES[fname]
        scale = st.size / face.upm
        buf = hb.Buffer()
        buf.add_str(chunk)
        buf.guess_segment_properties()
        hb.shape(face.font, buf, {"kern": True, "liga": True})
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            name = face.order[info.codepoint]
            out.append((fname, name, x + pos.x_offset * scale, pos.y_offset * scale))
            x += pos.x_advance * scale + st.tracking * st.size
    return out, x - st.tracking * st.size


def width(text: str, st: Style) -> float:
    return shape(text, st)[1]


def _n(v: float) -> str:
    s = f"{v:.1f}"
    return s[:-2] if s.endswith(".0") else s


def outline(text: str, st: Style, x: float, y: float) -> str:
    """SVG path data for text with its baseline at (x, y)."""
    glyphs, _ = shape(text, st)
    parts = []
    for fname, name, gx, gy in glyphs:
        face = FACES[fname]
        s = st.size / face.upm
        pen = SVGPathPen(face.glyphs, ntos=_n)
        face.glyphs[name].draw(TransformPen(pen, (s, 0, 0, -s, x + gx, y - gy)))
        parts.append(pen.getCommands())
    return "".join(p for p in parts if p)


def path(text: str, st: Style, x: float, y: float, cls: str = "", fill: str | None = None) -> str:
    d = outline(text, st, x, y)
    c = f' class="{cls}"' if cls else ""
    return f'<path{c} fill="{fill or st.fill}" d="{d}"/>'


def wrap(tokens, max_w: float, space: float):
    """Greedy line breaking. tokens: [(text, style)] for single words."""
    lines, line, w = [], [], 0.0
    for tok in tokens:
        tw = tok[2]
        add = tw if not line else space + tw
        if line and w + add > max_w:
            lines.append(line)
            line, w = [tok], tw
        else:
            line.append(tok)
            w += add
    if line:
        lines.append(line)
    return lines


def words(runs, sans: Style, italic: Style):
    """[(text, accent?)] -> word tokens (text, style, width)."""
    toks = []
    for text, accent in runs:
        st = italic if accent else sans
        for w in text.split():
            toks.append((w, st, width(w, st)))
    return toks


def svg(w: float, h: float, body: str, title: str, style: str = "", bg: str | None = None) -> str:
    rect = f'<rect width="100%" height="100%" fill="{bg}"/>' if bg else ""
    css = f"<style>{style}</style>" if style else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_n(w)} {_n(h)}" '
        f'width="{_n(w)}" height="{_n(h)}" role="img" aria-label="{title}">'
        f"<title>{title}</title>{css}{rect}{body}</svg>"
    )


def write(name: str, content: str):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(content, encoding="utf-8")
    print(f"  {name:<28} {len(content) / 1024:7.1f} KB")


def themed(name: str, build):
    """Write name-dark.svg and name-light.svg for transparent-background art."""
    write(f"{name}-dark.svg", build(WHITE, GREY, HAIR_DARK))
    write(f"{name}-light.svg", build(BLACK, LIGHT_GREY, HAIR_LIGHT))


def data_uri(img: Image.Image, fmt="JPEG", quality=72) -> str:
    buf = io.BytesIO()
    img.save(buf, fmt, quality=quality, method=6) if fmt == "WEBP" else img.save(buf, fmt, quality=quality, optimize=True, progressive=True)
    mime = "image/webp" if fmt == "WEBP" else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode()


def cover(img: Image.Image, w: int, h: int, focus_y: float = 0.5) -> Image.Image:
    r = max(w / img.width, h / img.height)
    img = img.resize((round(img.width * r), round(img.height * r)), Image.LANCZOS)
    left, top = (img.width - w) // 2, round((img.height - h) * focus_y)
    return img.crop((left, top, left + w, top + h))


# ── Pieces ──────────────────────────────────────────────────────────────

def sf_paths(portfolio: Path):
    """S and F outlines of the site's SF ligature (src/lib/sfLogo.js, Suisse Bold)."""
    js = (portfolio / "src/lib/sfLogo.js").read_text(encoding="utf-8")
    grab = lambda name: re.search(rf'export const {name}\s*=\s*"([^"]+)"', js).group(1)
    f_x = float(re.search(r"LIG_F_X = ([\d.]+)", js).group(1))
    return grab("S_PATH"), grab("F_PATH"), f_x


def ligature(portfolio: Path, fill: str, uid: str = "sf") -> str:
    """The SF ligature, 40.54 x 30 units: the F's stem grows out of the S's bowl."""
    s_path, f_path, f_x = sf_paths(portfolio)
    return (
        f'<defs><mask id="{uid}" maskUnits="userSpaceOnUse" x="-2" y="-2" width="44.54" height="34">'
        f'<rect x="-2" y="-2" width="44.54" height="34" fill="#fff"/>'
        f'<path d="{f_path}" transform="translate({f_x} 0)" fill="#000" stroke="#000" stroke-width="2.2" stroke-linejoin="miter"/>'
        f'</mask></defs><path d="{s_path}" fill="{fill}" mask="url(#{uid})"/>'
        f'<path d="{f_path}" transform="translate({f_x} 0)" fill="{fill}"/>'
    )


EASE_OUT = "cubic-bezier(.16,1,.3,1)"
REDUCED = "@media (prefers-reduced-motion: reduce){*{animation:none!important}}"


def hero(portfolio: Path):
    W, H, M = 1280, 640, 28
    video = cv2.VideoCapture(str(portfolio / "public/assets/videos/hero-loop.webm"))
    frames = []
    for i in (44, 78, 282, 486):  # café, SHARP glass, Ruki ring, concrete: no baked-in captions
        video.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, f = video.read()
        if ok:
            img = Image.fromarray(cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
            frames.append(data_uri(cover(img, W, H), quality=62))

    # Name: "Shalon" in Suisse, "Fernando" in Apparel italic, edge to edge.
    probe = 100
    sh, fe = Style("sans", probe, -0.06), Style("italic", probe, -0.04)
    gap = 0.22 * probe
    total = width("Shalon", sh) + gap + width("Fernando", fe)
    size = probe * (W - 2 * M) / total
    sh, fe = Style("sans", size, -0.06), Style("italic", size, -0.04)
    gap = 0.22 * size
    base = H - 44
    x_fe = M + width("Shalon", sh) + gap

    tag_sans, tag_it = Style("sans", 23, -0.01), Style("italic", 23, -0.02)
    toks = words([("A Software Engineer", True),
                  ("building scalable software and AI systems for teams that decide to move forward.", False)],
                 tag_sans, tag_it)
    lines = wrap(toks, 560, width(" ", tag_sans))
    tag = []
    for li, line in enumerate(lines):
        lw = sum(t[2] for t in line) + width(" ", tag_sans) * (len(line) - 1)
        x, y = (W - lw) / 2, 64 + li * 30
        for t, st, tw in line:
            tag.append(outline(t, st, x, y))
            x += tw + width(" ", tag_sans)

    bg = "".join(
        f'<image href="{u}" width="{W}" height="{H}" preserveAspectRatio="xMidYMid slice"'
        + (f' class="f" style="animation-delay:{4 * i}s" opacity="0"' if i else "")
        + "/>"
        for i, u in enumerate(frames)
    )
    scrim = (
        '<defs><linearGradient id="t" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-opacity=".6"/><stop offset=".35" stop-opacity="0"/></linearGradient>'
        '<linearGradient id="b" x1="0" y1="1" x2="0" y2="0">'
        '<stop offset="0" stop-opacity=".8"/><stop offset=".5" stop-opacity="0"/></linearGradient></defs>'
        f'<rect width="{W}" height="{H}" fill="#000" opacity=".28"/>'
        f'<rect width="{W}" height="{H}" fill="url(#t)"/><rect width="{W}" height="{H}" fill="url(#b)"/>'
    )
    mark = f'<g transform="translate({M} 24) scale(.72)">{ligature(portfolio, WHITE, "hm")}</g>'
    body = (
        bg + scrim + mark
        + f'<path class="t" fill="{WHITE}" d="{"".join(tag)}"/>'
        + f'<path class="l" fill="{WHITE}" d="{outline("Shalon", sh, M, base)}"/>'
        + f'<path class="r" fill="{WHITE}" d="{outline("Fernando", fe, x_fe, base)}"/>'
    )
    travel = round(W * 0.38)
    css = (
        f"@keyframes l{{from{{opacity:0;transform:translateX(-{travel}px);filter:blur(14px)}}to{{opacity:1;transform:none;filter:none}}}}"
        f"@keyframes r{{from{{opacity:0;transform:translateX({travel}px);filter:blur(14px)}}to{{opacity:1;transform:none;filter:none}}}}"
        "@keyframes t{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}"
        "@keyframes f{0%{opacity:0}5%{opacity:1}25%{opacity:1}30%{opacity:0}100%{opacity:0}}"
        f".l{{animation:l 1.5s {EASE_OUT} .15s both}}.r{{animation:r 1.5s {EASE_OUT} .15s both}}"
        ".t{animation:t .9s cubic-bezier(.22,1,.36,1) .1s both}"
        ".f{animation:f 16s linear infinite backwards}"
        + REDUCED
    )
    write("hero.svg", svg(W, H, body, "Shalon Fernando. A Software Engineer building scalable software and AI systems for teams that decide to move forward.", css, BLACK))


LINKS = ["Portfolio", "LinkedIn", "Medium", "Email", "Resume"]


def links():
    st = Style("sans", 14, 0)
    for i, label in enumerate(LINKS):
        text = label.upper()
        w = width(text, st)
        slash = i < len(LINKS) - 1
        sw = width(" / ", st) if slash else 0

        def build(fg, grey, _h, text=text, w=w, sw=sw, slash=slash, label=label):
            body = path(text, st, 0, 15, fill=fg)
            if slash:
                body += path(" / ", st, w, 15, fill=grey)
            return svg(w + sw, 20, body, label)

        themed(f"link-{label.lower()}", build)


def title(name: str, plain: str, accent: str, label: str):
    sans, it = Style("sans", 64, -0.05), Style("italic", 64, -0.03)
    wp = width(plain, sans) if plain else 0
    gap = width(" ", sans) if plain and not accent.startswith(".") else 0

    def build(fg, _g, _h):
        body = (path(plain, sans, 0, 62, fill=fg) if plain else "") + path(accent, it, wp + gap, 62, fill=fg)
        return svg(wp + gap + width(accent, it) + 4, 80, body, label)

    themed(f"title-{name}", build)


def statement(portfolio: Path):
    W, size = 1000, 44
    sans, it = Style("sans", size, -0.035), Style("italic", size, -0.03)
    runs = [("I’m Shalon,", False), ("\0pill", False),
            ("a software engineer at ClusterX and final-year student at SLIIT, building", False),
            ("scalable products", True), ("and", False), ("AI systems", True), ("from", False),
            ("first commit", True), ("to production.", False)]
    toks = []
    pill_w, pill_h = size * 1.7, size * 0.8
    for text, accent in runs:
        if text == "\0pill":
            toks.append(("\0pill", None, pill_w))
        else:
            toks += words([(text, accent)], sans, it)
    sp = width(" ", sans) * 1.1
    lines = wrap(toks, W, sp)
    lh = size * 1.12
    avatar = Image.open(portfolio / "public/assets/images/avatar.webp").convert("RGB")
    face = data_uri(cover(avatar, round(pill_w * 2), round(pill_h * 2)), quality=80)
    alt = "I’m Shalon, a software engineer at ClusterX and final-year student at SLIIT, building scalable products and AI systems from first commit to production."

    def build(fg, _g, _h):
        out = []
        for li, line in enumerate(lines):
            x, y = 0.0, size + li * lh
            for text, st, tw in line:
                if st is None:
                    top = y - size * 0.68
                    out.append(
                        f'<clipPath id="p"><rect x="{_n(x)}" y="{_n(top)}" width="{_n(pill_w)}" height="{_n(pill_h)}" rx="{_n(pill_h / 2)}"/></clipPath>'
                        f'<image href="{face}" x="{_n(x)}" y="{_n(top)}" width="{_n(pill_w)}" height="{_n(pill_h)}" clip-path="url(#p)" preserveAspectRatio="xMidYMid slice"/>'
                    )
                else:
                    out.append(path(text, st, x, y, fill=fg))
                x += tw + sp
        return svg(W, size + (len(lines) - 1) * lh + size * 0.32, "".join(out), alt)

    themed("statement", build)


PROJECTS = [
    dict(slug="ruki", name="Ruki", kind="AI shopping agent", when="Jun - Jul 2026",
         desc="Multi-agent shopping concierge for Kapruka, in English, Sinhala and Tanglish. Built solo in 33 days and wired to Kapruka’s live MCP server.",
         stack="Next.js / FastAPI / Gemini / MCP / PostgreSQL / Cloud Run"),
    dict(slug="fraudguard", name="FraudGuard AI", kind="B2B risk engine", when="Feb - Jul 2026",
         desc="Real-time fraud scoring with SHAP explanations, a merchant API and an audit agent.",
         stack="Next.js / FastAPI / XGBoost / SHAP / Stripe"),
    dict(slug="candidfit", name="CandidFit", kind="blind CV screening", when="May - Nov 2026",
         desc="Screens CVs blind, ranks by verified evidence and runs the hiring pipeline.",
         stack="Next.js / FastAPI / Azure OpenAI / Supabase"),
    dict(slug="resq", name="ResQ Hub", kind="flood response", when="Aug 2025 - May 2026",
         desc="Live river data, passwordless SOS and volunteer dispatch for Sri Lanka.",
         stack="React / React Native / Node.js / Socket.io / MongoDB"),
    dict(slug="joule", name="Joule", kind="solar energy trading", when="Sep - Oct 2026",
         desc="Solar microgrid trading across web, native Android and a C# Web API.",
         stack="ASP.NET Core / MongoDB / React / Kotlin"),
]


def project_card(portfolio: Path, p: dict, W: int):
    pad = 28 if W > 800 else 22
    # The featured card runs wide (2.3:1) so it doesn't eat the page; halves stay 16:9.
    img_h = round(W / 2.3) if W > 800 else round(W * 9 / 16)
    poster = Image.open(portfolio / f"public/assets/videos/projects/posters/{p['slug']}.webp").convert("RGB")
    scale = 2 if W < 800 else 1
    uri = data_uri(cover(poster, W * scale, img_h * scale, 0.55), quality=70)

    big = W > 800
    name_st = Style("sans", 34 if big else 28, -0.04)
    kind_st = Style("italic", 34 if big else 28, -0.03)
    when_st = Style("italic", 18 if big else 16, -0.01, GREY)
    desc_sans = Style("sans", 18 if big else 16.5, -0.01, GREY)
    stack_st = Style("sans", 12, 0.02, GREY)

    y = img_h + pad + name_st.size * 0.8
    body = [f'<image href="{uri}" width="{W}" height="{img_h}" preserveAspectRatio="xMidYMid slice"/>']
    body.append(path(p["name"], name_st, pad, y))
    nx = pad + width(p["name"], name_st) + width(", ", name_st) * 0.55
    body.append(path(",", name_st, pad + width(p["name"], name_st), y))
    body.append(path(p["kind"], kind_st, nx + 4, y))
    body.append(path(p["when"], when_st, W - pad - width(p["when"], when_st), y))

    toks = words([(p["desc"], False)], desc_sans, desc_sans)
    lines = wrap(toks, W - 2 * pad - (180 if big else 0), width(" ", desc_sans))
    y += 14
    for line in lines:
        y += desc_sans.size * 1.35
        x = pad
        for t, st, tw in line:
            body.append(path(t, st, x, y))
            x += tw + width(" ", desc_sans)
    y += 26
    body.append(path(p["stack"].upper(), stack_st, pad, y))
    H = y + pad
    alt = f"{p['name']}, {p['kind']}. {p['desc']}"
    write(f"work-{p['slug']}.svg", svg(W, H, "".join(body), alt, bg=BLACK))


AWARDS = [
    ("First place, AI Innovation Challenge", "SLIIT CodeFest, with IFS", "2026"),
    ("Selected builder, Kapruka Agent Challenge", "Chosen from 700+ developers for Ruki", "2026"),
    ("Eleventh of 312+, Sansa Data Science Challenge", "Algorithm and data science track", "2026"),
    ("Winner, SLIIT MiniHackathon", "MS Club and IFESC", "2025"),
    ("First runner-up and team lead, ReviveNation", "SLIIT Codefest, for ResQ Hub", "2025"),
    ("Second runner-up, IntelliCon AI Hackathon", "AIESEC in SLIIT, for LegalAid AI", "2025"),
]


def recognition():
    W, row = 1000, 86
    t_st, m_st, y_st = Style("sans", 25, -0.03), Style("sans", 15, -0.005), Style("italic", 25, -0.02)
    alt = "Recognition. " + " ".join(f"{a}, {b}, {c}." for a, b, c in AWARDS)

    def build(fg, grey, hair):
        out = [f'<rect y="0" width="{W}" height="1" fill="{hair}"/>']
        for i, (title_, meta, year) in enumerate(AWARDS):
            top = i * row
            out.append(path(title_, t_st, 0, top + 38, fill=fg))
            out.append(path(meta, m_st, 0, top + 64, fill=grey))
            out.append(path(year, y_st, W - width(year, y_st), top + 38, fill=fg))
            out.append(f'<rect y="{top + row - 1}" width="{W}" height="1" fill="{hair}"/>')
        return svg(W, len(AWARDS) * row, "".join(out), alt)

    themed("recognition", build)


STACK = [
    ("Languages", "TypeScript, JavaScript, Python, Java, C#, C++, Kotlin, SQL"),
    ("Frontend and mobile", "React, Next.js, React Native, Tailwind CSS, Jetpack Compose, Flutter"),
    ("Backend", "FastAPI, Node.js, Express, Spring Boot, ASP.NET Core, WebSockets, Better Auth"),
    ("Applied AI", "Multi-agent systems, MCP, RAG with LangChain and FAISS, Gemini, Azure OpenAI, Hugging Face, XGBoost, SHAP"),
    ("Data", "PostgreSQL, MongoDB, MySQL, TimescaleDB, Redis, Supabase, Snowflake"),
    ("Cloud and DevOps", "Docker, Kubernetes, Helm, GitHub Actions, AWS S3, Cloud Run, Railway, Vercel, Caddy, Inngest"),
    ("Reliability", "Prometheus, Grafana, Chaos Mesh, CodeQL, readiness and liveness probes"),
    ("Testing and craft", "JUnit 5, Mockito, JaCoCo, Postman, Figma, Jira, Agile"),
]


def stack():
    W, col_gap = 1000, 56
    col_w = (W - col_gap) / 2
    lab, txt = Style("sans", 12.5, 0.02), Style("sans", 19, -0.015)
    sp = width(" ", txt)
    blocks = []
    for label, items in STACK:
        lines = wrap(words([(items, False)], txt, txt), col_w, sp)
        blocks.append((label, lines))
    rows = [blocks[i:i + 2] for i in range(0, len(blocks), 2)]
    heights = [max(26 + len(b[1]) * 27 for b in r) + 34 for r in rows]
    alt = "Stack. " + " ".join(f"{a}: {b}." for a, b in STACK)

    def build(fg, grey, hair):
        out, top = [], 0
        for r, h in zip(rows, heights):
            out.append(f'<rect y="{top}" width="{W}" height="1" fill="{hair}"/>')
            for ci, (label, lines) in enumerate(r):
                x0 = ci * (col_w + col_gap)
                out.append(path(label.upper(), lab, x0, top + 30, fill=grey))
                for li, line in enumerate(lines):
                    x, y = x0, top + 58 + li * 27
                    for t, st, tw in line:
                        out.append(path(t, st, x, y, fill=fg))
                        x += tw + sp
            top += h
        return svg(W, top, "".join(out), alt)

    themed("stack", build)


def footer_mark(portfolio: Path):
    """The site's favicon tile: white SF ligature on a black rounded square."""
    tile = f'<rect width="64" height="64" rx="12" fill="{BLACK}"/><g transform="translate(7.5 14.5) scale(1.2)">{ligature(portfolio, WHITE, "fm")}</g>'
    write("mark.svg", svg(64, 64, tile, "Shalon Fernando SF monogram"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--portfolio", type=Path, default=Path("F:/Portfolio_v2/shalon-fernando.dev"))
    ap.add_argument("--fallback", type=Path, required=True, help="Inter Tight Regular (static TTF)")
    a = ap.parse_args()
    fonts = a.portfolio / "public/assets/fonts/web"
    FACES["sans"] = Face(fonts / "Suisse-Regular.woff2")
    FACES["italic"] = Face(fonts / "Apparel-RegularIt.woff2")
    FACES["fallback"] = Face(a.fallback)

    print(f"Writing to {OUT}")
    hero(a.portfolio)
    links()
    statement(a.portfolio)
    title("work", "Selected", "work.", "Selected work.")
    title("recognition", "Recognition", ".", "Recognition.")
    title("writing", "Behind the", "code.", "Behind the code.")
    title("stack", "What I build", "with.", "What I build with.")
    title("github", "On", "GitHub.", "On GitHub.")
    project_card(a.portfolio, PROJECTS[0], 1200)
    for p in PROJECTS[1:]:
        project_card(a.portfolio, p, 600)
    recognition()
    stack()
    footer_mark(a.portfolio)


if __name__ == "__main__":
    main()
