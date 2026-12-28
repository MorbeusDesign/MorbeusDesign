#!/usr/bin/env python3
"""Build the animated profile hero and closing banner (assets/{hero,cta}-{light,dark}.svg).

The hero is a single SVG so that logo, name and roles stay aligned at every
width. GitHub serves README images through a proxy that blocks external
requests, so the typeface (Geist, OFL) is subset to the characters actually used and
embedded as a base64 WOFF2.

Run locally after changing texts or colours (needs: pip install fonttools brotli):

    python3 tools/build_hero.py
"""

from __future__ import annotations

import base64
import html
import io
import math
import re
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parents[1]
FONT_SOURCE = ROOT / "assets" / "fonts" / "Geist-Variable.woff2"
# Single-path mark from the 28 Dec 2026 logo set: no clipped halves, so no seam.
LOGO_SOURCE = ROOT / "tools" / "logo-mark.svg"

WIDTH, HEIGHT = 900, 320
CX, CY = 168, 160  # centre of the seal

EYEBROW = "MORBEUS DEVELOPMENT · COLOGNE · WORKING WORLDWIDE"
NAME = "Fabio Trupia"
ROLES = [
    "WordPress Custom Themes Expert",
    "Design System Expert",
    "Brand Designer",
    "Full-Stack Developer",
    "Data Analysis Expert",
    "AI Integration Expert",
]
TAGLINE = "Websites, brands and data products, built with care since 2012."
RING_TEXT = "MORBEUSDEVELOPMENT.COM · DESIGN · CODE · DATA · AI · "
CTA_EYEBROW = "AVAILABLE FOR NEW PROJECTS"
CTA_TITLE = "Let's build something together."
CTA_TEXT = "Freelance, contract or remote role, anywhere in the world."
CTA_BUTTON = "Get in touch  →"

# Link buttons under the hero: (file slug, label, icon). Each is its own SVG
# so the README can wrap it in a link.
LINKS = [
    ("website", "morbeusdevelopment.com", "mark"),
    ("linkedin", "LinkedIn", "linkedin"),
    ("facebook", "Facebook", "facebook"),
    ("medium", "Medium", "medium"),
]
STATUS = [
    "Available for freelance, contract & remote work",
    "Clients worldwide",
    "Building for the web since 2012",
]
ICON_DIR = Path(__file__).resolve().parent / "icons"

# Tiles for the AI coding agents row of the tech stack, drawn like skillicons.dev.
AI_TOOLS = ["claudecode", "codex", "geminicli"]

# "What I do" cards: (title, description, icon).
SERVICES = [
    ("WordPress Custom Themes", "Block themes and Full Site Editing, custom and dynamic blocks, plugins, REST API and WooCommerce. No page builders, WPCS-clean PHP.", "wordpress"),
    ("Design Systems", "Tokens for colour, type and spacing, fluid typography and component libraries that stay consistent from Figma to production.", "grid"),
    ("Brand Design", "Logos, visual identities and brand guidelines that carry over cleanly into the product and the website.", "shapes"),
    ("Full-Stack Development", "React, Next.js and Astro on the front end, PHP, Node.js and Python on the back end, with SQL databases and clean APIs.", "code"),
    ("Data Analysis", "Python, pandas and Jupyter for cleaning, analysing and visualising data, from one-off reports to Streamlit dashboards.", "chart"),
    ("AI Integration", "LLM APIs, assistants and automations wired into real workflows, with attention to privacy, cost and reliability.", "spark"),
]
ROLE_SECONDS = 3.2  # each role stays this long, including its fades

THEMES = {
    "light": {
        "title": "#0f172a",
        "muted": "#566579",
        "accent": "#0f766e",  # 5.4:1 on white, AA for small text
        "accent_2": "#0369a1",
        "line": "#cbd5e1",
        "tick": "#94a3b8",
        "disc_from": "#000000",
        "disc_to": "#000000",
        "disc_edge": "#000000",
        "mark": "#ffffff",
        "ring_text": "#475569",
        "planet": "#0d9488",
        "electron": "#0369a1",
        "surface": "#ffffff",
        "logo_disc": "#000000",
        "logo_ink": "#ffffff",
        "card_line": "#e2e8f0",
        "shadow": "#0f172a",
        "shadow_near": ".06",
        "shadow_far": ".10",
        "accent_soft": "#f0fdfa",
        "accent_line": "#99f6e4",
    },
    "dark": {
        "title": "#f0f6fc",
        "muted": "#8b949e",
        "accent": "#2dd4bf",
        "accent_2": "#38bdf8",
        "line": "#30363d",
        "tick": "#484f58",
        "disc_from": "#000000",
        "disc_to": "#000000",
        "disc_edge": "#3d444d",
        "mark": "#ffffff",
        "ring_text": "#9aa4b1",
        "planet": "#2dd4bf",
        "electron": "#38bdf8",
        "surface": "#161b22",
        "logo_disc": "#ffffff",
        "logo_ink": "#000000",
        "card_line": "#30363d",
        "shadow": "#000000",
        "shadow_near": ".5",
        "shadow_far": ".55",
        "accent_soft": "#0f2a2a",
        "accent_line": "#134e4a",
    },
}


def embedded_font() -> str:
    """Subset the variable font to the hero's characters; keep the weight axis."""
    font = TTFont(FONT_SOURCE)
    text = "".join([EYEBROW, NAME, TAGLINE, RING_TEXT, *ROLES, CTA_EYEBROW, CTA_TITLE, CTA_TEXT, CTA_BUTTON,
                    *(label for _, label, _ in LINKS), *STATUS, "in",
                    *(title + text for title, text, _ in SERVICES)])
    options = subset.Options()
    options.flavor = "woff2"
    options.layout_features = ["kern", "liga"]
    subsetter = subset.Subsetter(options)
    subsetter.populate(text=text)
    subsetter.subset(font)
    buffer = io.BytesIO()
    font.flavor = "woff2"
    font.save(buffer)
    return base64.b64encode(buffer.getvalue()).decode()


_METRICS: dict = {}


def text_width(text: str, size: float, weight: int = 600) -> float:
    """Advance width of text in the embedded face, for sizing pills exactly."""
    if weight not in _METRICS:
        font = instancer.instantiateVariableFont(TTFont(FONT_SOURCE), {"wght": weight})
        _METRICS[weight] = (font.getBestCmap(), font["hmtx"].metrics, font["head"].unitsPerEm)
    cmap, metrics, upem = _METRICS[weight]
    return sum(metrics[cmap[ord(ch)]][0] for ch in text if ord(ch) in cmap) * size / upem


def font_face(font_data: str) -> str:
    return (
        '@font-face { font-family: "Geist"; font-weight: 100 900; '
        f'src: url(data:font/woff2;base64,{font_data}) format("woff2"); }}\n'
        '  text { font-family: "Geist", "Segoe UI", Helvetica, Arial, sans-serif; }'
    )


def icon(kind: str, x: float, y: float, size: float, theme: dict) -> str:
    """Brand glyph for a link pill. Facebook and Medium paths come from Simple Icons (CC0)."""
    if kind == "mark":
        disc, ink = theme["logo_disc"], theme["logo_ink"]
        view_box, mark = logo_inner(ink)
        return (
            f'<circle cx="{x + size / 2}" cy="{y + size / 2}" r="{size / 2}" fill="{disc}"/>'
            f'<svg x="{x + size * .2}" y="{y + size * .26}" width="{size * .6}" height="{size * .47}" viewBox="{view_box}">{mark}</svg>'
        )
    if kind == "linkedin":
        return (
            f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="4" fill="#0a66c2"/>'
            f'<text x="{x + size / 2}" y="{y + size * .76}" text-anchor="middle" '
            f'style="font-size:{size * .68:.1f}px;font-weight:700;fill:#fff">in</text>'
        )
    colours = {"facebook": "#0866ff", "medium": theme["title"]}
    path = re.search(r' d="([^"]+)"', (ICON_DIR / f"{kind}.svg").read_text()).group(1)
    return (
        f'<svg x="{x}" y="{y}" width="{size}" height="{size}" viewBox="0 0 24 24">'
        f'<path fill="{colours[kind]}" d="{path}"/></svg>'
    )


def render_link(label: str, kind: str, theme: dict, font_data: str) -> str:
    height, pad, icon_size, gap, size = 44, 18, 20, 10, 15.5
    width = round(pad + icon_size + gap + text_width(label, size) + pad + 2)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(label)}">
<style>
  {font_face(font_data)}
  .label {{ font-size: {size}px; font-weight: 600; fill: {theme['title']}; }}
</style>
<rect x=".5" y=".5" width="{width - 1}" height="{height - 1}" rx="{height / 2 - .5}" fill="{theme['surface']}" stroke="{theme['line']}"/>
{icon(kind, pad, (height - icon_size) / 2, icon_size, theme)}
<text class="label" x="{pad + icon_size + gap}" y="{height / 2 + size * .35:.1f}">{html.escape(label)}</text>
</svg>
"""


def render_status(theme: dict, font_data: str) -> str:
    """One strip with the availability facts; the first item carries a live dot."""
    height, size, sep = 40, 14, 34
    widths = [text_width(item, size, 500) for item in STATUS]
    width = round(24 + 16 + sum(widths) + sep * (len(STATUS) - 1) + 24)
    parts, x = [], 24.0
    cy = height / 2
    parts.append(f'<circle class="pulse" cx="{x + 4}" cy="{cy}" r="4" fill="{theme["accent"]}"/>')
    parts.append(f'<circle cx="{x + 4}" cy="{cy}" r="4" fill="{theme["accent"]}"/>')
    x += 16
    for index, (item, item_width) in enumerate(zip(STATUS, widths)):
        cls = "strong" if index == 0 else "item"
        parts.append(f'<text class="{cls}" x="{x:.1f}" y="{cy + size * .35:.1f}">{html.escape(item)}</text>')
        x += item_width
        if index < len(STATUS) - 1:
            parts.append(f'<circle cx="{x + sep / 2:.1f}" cy="{cy}" r="1.6" fill="{theme["tick"]}"/>')
            x += sep
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape('. '.join(STATUS))}">
<style>
  {font_face(font_data)}
  .item   {{ font-size: {size}px; font-weight: 500; fill: {theme['muted']}; }}
  .strong {{ font-size: {size}px; font-weight: 500; fill: {theme['accent']}; }}
  .pulse  {{ transform-box: fill-box; transform-origin: center; animation: pulse 2.4s ease-out infinite; }}
  @keyframes pulse {{ 0% {{ transform: scale(1); opacity: .6; }} 70%, 100% {{ transform: scale(3.2); opacity: 0; }} }}
  @media (prefers-reduced-motion: reduce) {{ .pulse {{ animation: none; opacity: 0; }} }}
</style>
<rect x=".5" y=".5" width="{width - 1}" height="{height - 1}" rx="{height / 2 - .5}" fill="{theme['accent_soft']}" stroke="{theme['accent_line']}"/>
{chr(10).join(parts)}
</svg>
"""


def wrap(text: str, size: float, max_width: float, weight: int = 400) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if text_width(candidate, size, weight) <= max_width or not line:
            line = candidate
        else:
            lines.append(line)
            line = word
    return lines + [line]


def service_icon(kind: str, x: float, y: float, colour: str) -> str:
    """24px line icons, drawn in the accent colour."""
    g = f'<g transform="translate({x} {y})" fill="none" stroke="{colour}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    shapes = {
        "grid": '<rect x="2" y="2" width="8" height="8" rx="2"/><rect x="14" y="2" width="8" height="8" rx="2"/><rect x="2" y="14" width="8" height="8" rx="2"/><circle cx="18" cy="18" r="4"/>',
        "shapes": '<path d="M12 2 L17 10 H7 Z"/><circle cx="6.5" cy="17.5" r="4.5"/><rect x="13" y="13" width="9" height="9" rx="1.5"/>',
        "code": '<path d="M8 6 L2 12 L8 18"/><path d="M16 6 L22 12 L16 18"/><path d="M14 3 L10 21"/>',
        "chart": '<path d="M3 21 H21"/><rect x="5" y="12" width="3" height="6"/><rect x="10.5" y="7" width="3" height="11"/><rect x="16" y="3" width="3" height="15"/>',
        "spark": '<path d="M12 2 L14 10 L22 12 L14 14 L12 22 L10 14 L2 12 L10 10 Z"/><path d="M19 2 V6 M17 4 H21"/>',
    }
    if kind == "wordpress":
        path = re.search(r' d="([^"]+)"', (ICON_DIR / "wordpress.svg").read_text()).group(1)
        return f'<svg x="{x}" y="{y}" width="24" height="24" viewBox="0 0 24 24"><path fill="{colour}" d="{path}"/></svg>'
    return g + shapes[kind] + "</g>"


def render_services(theme: dict, font_data: str) -> str:
    """Six raised cards, three per row, with a soft drop shadow."""
    columns, card_w, gap, margin = 3, 276, 18, 12
    inner = card_w - 48
    # Every card gets the height of the longest description.
    most_lines = max(len(wrap(text, 14, inner)) for _, text, _ in SERVICES)
    card_h = 126 + (most_lines - 1) * 21 + 30
    width = margin * 2 + columns * card_w + (columns - 1) * gap
    rows = math.ceil(len(SERVICES) / columns)
    height = margin * 2 + rows * card_h + (rows - 1) * gap + 8
    cards = []
    for index, (title, text, kind) in enumerate(SERVICES):
        cx = margin + (index % columns) * (card_w + gap)
        cy = margin + (index // columns) * (card_h + gap)
        lines = wrap(text, 14, inner)
        body = "".join(
            f'<tspan x="{cx + 24}" dy="{0 if n == 0 else 21}">{html.escape(line)}</tspan>'
            for n, line in enumerate(lines)
        )
        cards.append(
            f'<g class="card" style="animation-delay:{index * 0.08:.2f}s">'
            f'<rect x="{cx}" y="{cy}" width="{card_w}" height="{card_h}" rx="16" fill="{theme["surface"]}" stroke="{theme["card_line"]}" filter="url(#lift)"/>'
            f'<rect x="{cx + 24}" y="{cy + 24}" width="44" height="44" rx="12" fill="{theme["accent_soft"]}" stroke="{theme["accent_line"]}"/>'
            f'{service_icon(kind, cx + 34, cy + 34, theme["accent"])}'
            f'<text class="title" x="{cx + 24}" y="{cy + 98}">{html.escape(title)}</text>'
            f'<text class="body" x="{cx + 24}" y="{cy + 126}">{body}</text></g>'
        )
    label = ". ".join(f"{title}: {text}" for title, text, _ in SERVICES)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(label)}">
<title>What I do</title>
<style>
  {font_face(font_data)}
  .title {{ font-size: 17px; font-weight: 600; letter-spacing: -.01em; fill: {theme['title']}; }}
  .body  {{ font-size: 14px; font-weight: 400; fill: {theme['muted']}; }}
  .card  {{ opacity: 0; animation: rise .7s cubic-bezier(.2,.7,.2,1) forwards; }}
  @keyframes rise {{ from {{ opacity: 0; transform: translateY(10px); }} to {{ opacity: 1; transform: none; }} }}
  @media (prefers-reduced-motion: reduce) {{ .card {{ animation: none; opacity: 1; }} }}
</style>
<defs>
  <filter id="lift" x="-10%" y="-10%" width="120%" height="130%">
    <feDropShadow dx="0" dy="1" stdDeviation="1" flood-color="{theme['shadow']}" flood-opacity="{theme['shadow_near']}"/>
    <feDropShadow dx="0" dy="8" stdDeviation="9" flood-color="{theme['shadow']}" flood-opacity="{theme['shadow_far']}"/>
  </filter>
</defs>
{chr(10).join(cards)}
</svg>
"""


def render_ai_tiles() -> str:
    """Rounded dark tiles matching skillicons.dev (256 px, 300 px pitch)."""
    parts = []
    for index, name in enumerate(AI_TOOLS):
        source = (ICON_DIR / f"{name}.svg").read_text(encoding="utf-8")
        inner = re.search(r"<svg[^>]*>(.*)</svg>", source, re.S).group(1)
        inner = re.sub(r"<title>.*?</title>", "", inner)
        inner = inner.replace('id="', f'id="{name}-').replace("url(#", f"url(#{name}-")
        fill = ""
        x = index * 300
        parts.append(
            f'<g transform="translate({x} 0)"><rect width="256" height="256" rx="60" fill="#242938"/>'
            f'<svg x="56" y="56" width="144" height="144" viewBox="0 0 24 24"{fill}>{inner}</svg></g>'
        )
    width = len(AI_TOOLS) * 300 - 44
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="256" viewBox="0 0 {width} 256" '
        f'role="img" aria-label="Claude Code, Codex, Gemini CLI">{"".join(parts)}</svg>\n'
    )


def logo_inner(color: str) -> tuple[str, str]:
    """Return the mark's viewBox and inner markup, recoloured."""
    source = LOGO_SOURCE.read_text(encoding="utf-8")
    view_box = re.search(r'viewBox="([^"]+)"', source).group(1)
    inner = re.search(r"<svg[^>]*>(.*)</svg>", source, re.S).group(1)
    inner = re.sub(r'fill="#[0-9a-fA-F]{3,6}"', f'fill="{color}"', inner)
    return view_box, inner


def ticks(radius: float, count: int, color: str) -> str:
    lines = []
    for index in range(count):
        angle = 2 * math.pi * index / count
        length = 7 if index % 5 == 0 else 3.5
        x1, y1 = CX + radius * math.cos(angle), CY + radius * math.sin(angle)
        x2, y2 = CX + (radius - length) * math.cos(angle), CY + (radius - length) * math.sin(angle)
        lines.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}"/>')
    return f'<g stroke="{color}" stroke-width="1" stroke-linecap="round">{"".join(lines)}</g>'


def render(theme: dict, font_data: str) -> str:
    view_box, mark = logo_inner(theme["mark"])
    cycle = ROLE_SECONDS * len(ROLES)
    share = 100 / len(ROLES)  # percentage of the cycle owned by one role
    fade = share * 0.12

    roles_svg = "\n".join(
        f'<text class="role" x="372" y="214" style="animation-delay:{index * ROLE_SECONDS:.1f}s">'
        f"{html.escape(role)}</text>"
        for index, role in enumerate(ROLES)
    )

    # The ring text runs along a circle path; textLength makes it close
    # seamlessly whatever the font metrics are.
    ring_r = 98
    ring_len = 2 * math.pi * ring_r

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="Fabio Trupia, Morbeus Development: {html.escape(', '.join(ROLES))}">
<title>Fabio Trupia · Morbeus Development</title>
<style>
  @font-face {{ font-family: "Geist"; font-weight: 100 900; src: url(data:font/woff2;base64,{font_data}) format("woff2"); }}
  text {{ font-family: "Geist", "Segoe UI", Helvetica, Arial, sans-serif; }}
  .eyebrow {{ font-size: 12.5px; font-weight: 600; letter-spacing: .16em; fill: {theme['accent']}; }}
  .name    {{ font-size: 60px; font-weight: 700; letter-spacing: -.025em; fill: {theme['title']}; }}
  .role    {{ font-size: 27px; font-weight: 600; letter-spacing: -.01em; fill: url(#ink); opacity: 0;
             animation: role {cycle:.1f}s linear infinite; }}
  .tagline {{ font-size: 16px; font-weight: 400; fill: {theme['muted']}; }}
  .ring    {{ font-size: 10.5px; font-weight: 600; letter-spacing: .2em; fill: {theme['ring_text']}; }}
  .spin-cw  {{ transform-origin: {CX}px {CY}px; animation: spin 60s linear infinite; }}
  .spin-ccw {{ transform-origin: {CX}px {CY}px; animation: spin 45s linear infinite reverse; }}
  .orbit-a  {{ transform-origin: {CX}px {CY}px; animation: spin 14s linear infinite; }}
  .orbit-b  {{ transform-origin: {CX}px {CY}px; animation: spin 22s linear infinite reverse; }}
  .orbit-c  {{ transform-origin: {CX}px {CY}px; animation: spin 9s linear infinite; }}
  .breathe  {{ transform-origin: {CX}px {CY}px; animation: breathe 6s ease-in-out infinite; }}
  .intro    {{ opacity: 0; animation: intro .9s cubic-bezier(.2,.7,.2,1) forwards; }}
  @keyframes spin    {{ to {{ transform: rotate(360deg); }} }}
  @keyframes breathe {{ 50% {{ transform: scale(1.025); }} }}
  @keyframes intro   {{ from {{ opacity: 0; transform: translateY(10px); }} to {{ opacity: 1; transform: none; }} }}
  @keyframes role {{
    0%   {{ opacity: 0; transform: translateY(10px); }}
    {fade:.2f}%  {{ opacity: 1; transform: none; }}
    {share - fade:.2f}% {{ opacity: 1; transform: none; }}
    {share:.2f}% {{ opacity: 0; transform: translateY(-10px); }}
    100% {{ opacity: 0; }}
  }}
  @media (prefers-reduced-motion: reduce) {{
    .spin-cw, .spin-ccw, .orbit-a, .orbit-b, .orbit-c, .breathe, .intro, .role {{ animation: none; opacity: 1; transform: none; }}
    .role ~ .role {{ opacity: 0; }}
  }}
</style>
<defs>
  <linearGradient id="ink" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{theme['accent']}"/><stop offset="1" stop-color="{theme['accent_2']}"/></linearGradient>
  <radialGradient id="disc" cx=".35" cy=".3" r=".85"><stop offset="0" stop-color="{theme['disc_from']}"/><stop offset="1" stop-color="{theme['disc_to']}"/></radialGradient>
  <radialGradient id="glow"><stop offset="0" stop-color="{theme['planet']}" stop-opacity=".55"/><stop offset="1" stop-color="{theme['planet']}" stop-opacity="0"/></radialGradient>
  <path id="ring-path" d="M {CX - ring_r} {CY} a {ring_r} {ring_r} 0 1 1 {2 * ring_r} 0 a {ring_r} {ring_r} 0 1 1 {-2 * ring_r} 0"/>
</defs>

<!-- Seal: static guide rings, rotating tick ring and text, orbiting dots -->
<g fill="none" stroke="{theme['line']}" stroke-width="1">
  <circle cx="{CX}" cy="{CY}" r="150" stroke-dasharray="2 6"/>
  <circle cx="{CX}" cy="{CY}" r="134"/>
  <circle cx="{CX}" cy="{CY}" r="84"/>
  <line x1="{CX - 158}" y1="{CY}" x2="{CX - 140}" y2="{CY}"/><line x1="{CX + 140}" y1="{CY}" x2="{CX + 158}" y2="{CY}"/>
  <line x1="{CX}" y1="{CY - 158}" x2="{CX}" y2="{CY - 140}"/><line x1="{CX}" y1="{CY + 140}" x2="{CX}" y2="{CY + 158}"/>
</g>
<g class="spin-cw">{ticks(124, 120, theme['tick'])}</g>
<g class="spin-ccw"><text class="ring"><textPath href="#ring-path" textLength="{ring_len - 4:.1f}" lengthAdjust="spacing">{html.escape(RING_TEXT)}</textPath></text></g>

<g class="breathe">
  <circle cx="{CX}" cy="{CY}" r="76" fill="url(#disc)" stroke="{theme['disc_edge']}" stroke-width="1"/>
  <svg x="{CX - 46}" y="{CY - 36}" width="92" height="71" viewBox="{view_box}">{mark}</svg>
</g>

<g class="orbit-a"><circle cx="{CX + 134}" cy="{CY}" r="12" fill="url(#glow)"/><circle cx="{CX + 134}" cy="{CY}" r="4.5" fill="{theme['planet']}"/></g>
<g class="orbit-b"><circle cx="{CX - 150}" cy="{CY}" r="3" fill="{theme['electron']}"/></g>
<g class="orbit-c"><circle cx="{CX}" cy="{CY - 84}" r="2.6" fill="{theme['planet']}"/></g>

<!-- Text -->
<text class="eyebrow intro" x="372" y="96">{html.escape(EYEBROW)}</text>
<text class="name intro" x="368" y="160" style="animation-delay:.1s">{html.escape(NAME)}</text>
{roles_svg}
<text class="tagline intro" x="372" y="252" style="animation-delay:.3s">{html.escape(TAGLINE)}</text>
</svg>
"""


# Heartbeat of the CTA logo: rest, quick swell, settle, slow return.
BEAT_SCALES = (0.94, 1.06, 1.0, 0.94)
BEAT_TIMES = "0;.12;.24;1"
BEAT_SPLINES = ".4 0 .2 1;.4 0 .2 1;.4 0 .6 1"


def beat(size: float, centre: float = 0, sign: int = 1) -> str:
    """SMIL values for one geometric attribute across the beat."""
    return ";".join(f"{centre + sign * size * k:.2f}" for k in BEAT_SCALES)


def render_cta(theme: dict, font_data: str) -> str:
    """Closing call-to-action banner; the README wraps it in a link."""
    width, height, margin = 900, 210, 12
    view_box, mark = logo_inner(theme["mark"])
    outer_w, outer_h = width + 2 * margin, height + 2 * margin + 8
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{outer_w}" height="{outer_h}" viewBox="0 0 {outer_w} {outer_h}" role="img" aria-label="{html.escape(CTA_EYEBROW.title())}. {html.escape(CTA_TITLE)} {html.escape(CTA_TEXT)}">
<title>{html.escape(CTA_TITLE)}</title>
<style>
  @font-face {{ font-family: "Geist"; font-weight: 100 900; src: url(data:font/woff2;base64,{font_data}) format("woff2"); }}
  text {{ font-family: "Geist", "Segoe UI", Helvetica, Arial, sans-serif; }}
  .eyebrow {{ font-size: 12.5px; font-weight: 600; letter-spacing: .16em; fill: {theme['accent']}; }}
  .title   {{ font-size: 36px; font-weight: 700; letter-spacing: -.02em; fill: {theme['title']}; }}
  .text    {{ font-size: 16px; fill: {theme['muted']}; }}
  .button  {{ font-size: 16px; font-weight: 600; fill: #ffffff; }}
  .pulse   {{ transform-box: fill-box; transform-origin: center; animation: pulse 2.4s ease-out infinite; }}
  .ripple  {{ transform-origin: 780px 105px; opacity: 0; animation: ripple 4.5s cubic-bezier(.2,.6,.3,1) infinite; }}
  .shine   {{ animation: shine 4s ease-in-out infinite; }}
  @keyframes pulse {{ 0% {{ transform: scale(1); opacity: .6; }} 70%, 100% {{ transform: scale(3.2); opacity: 0; }} }}
  @keyframes ripple {{ 0% {{ transform: scale(1); opacity: .55; }} 80%, 100% {{ transform: scale(2.3); opacity: 0; }} }}
  @keyframes shine {{ 0%, 60% {{ transform: translateX(-160px); }} 100% {{ transform: translateX(260px); }} }}
  @media (prefers-reduced-motion: reduce) {{ .pulse, .ripple, .shine {{ animation: none; }} .ripple {{ opacity: 0; }} .pulse, .shine {{ opacity: 0; }} }}
</style>
<defs>
  <linearGradient id="btn" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#0f766e"/><stop offset="1" stop-color="#0369a1"/></linearGradient>
  <linearGradient id="gloss" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".35"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
  <radialGradient id="disc" cx=".35" cy=".3" r=".85"><stop offset="0" stop-color="{theme['disc_from']}"/><stop offset="1" stop-color="{theme['disc_to']}"/></radialGradient>
  <filter id="lift" x="-5%" y="-10%" width="110%" height="135%">
    <feDropShadow dx="0" dy="1" stdDeviation="1" flood-color="{theme['shadow']}" flood-opacity="{theme['shadow_near']}"/>
    <feDropShadow dx="0" dy="8" stdDeviation="9" flood-color="{theme['shadow']}" flood-opacity="{theme['shadow_far']}"/>
  </filter>
  <clipPath id="btn-clip"><rect x="40" y="140" width="190" height="46" rx="23"/></clipPath>
</defs>
<g transform="translate({margin} {margin})">
<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="16" fill="{theme['surface']}" stroke="{theme['card_line']}" filter="url(#lift)"/>

<circle class="pulse" cx="46" cy="46" r="4.5" fill="{theme['accent']}"/>
<circle cx="46" cy="46" r="4.5" fill="{theme['accent']}"/>
<text class="eyebrow" x="60" y="50">{html.escape(CTA_EYEBROW)}</text>
<text class="title" x="40" y="96">{html.escape(CTA_TITLE)}</text>
<text class="text" x="40" y="124">{html.escape(CTA_TEXT)}</text>

<rect x="40" y="140" width="190" height="46" rx="23" fill="url(#btn)"/>
<g clip-path="url(#btn-clip)"><rect class="shine" x="40" y="140" width="80" height="46" fill="url(#gloss)"/></g>
<text class="button" x="135" y="169" text-anchor="middle">{html.escape(CTA_BUTTON)}</text>

<!-- Logo with a heartbeat: it grows, settles, and sends out soft ripples -->
<g fill="none" stroke="{theme['tick']}" stroke-width="1.2">
  <circle class="ripple" cx="780" cy="105" r="34"/>
  <circle class="ripple" cx="780" cy="105" r="34" style="animation-delay:1.5s"/>
  <circle class="ripple" cx="780" cy="105" r="34" style="animation-delay:3s"/>
</g>
<!-- The beat animates geometry (SMIL) instead of a CSS scale: a scaled
     layer is rasterised once and stretched, which blurs the mark. -->
<circle cx="780" cy="105" r="34" fill="url(#disc)" stroke="{theme['disc_edge']}">
  <animate attributeName="r" dur="4.5s" repeatCount="indefinite" values="{beat(34)}" keyTimes="{BEAT_TIMES}" calcMode="spline" keySplines="{BEAT_SPLINES}"/>
</circle>
<svg x="760" y="90" width="40" height="30" viewBox="{view_box}">{mark}
  <animate attributeName="x" dur="4.5s" repeatCount="indefinite" values="{beat(20, 780, -1)}" keyTimes="{BEAT_TIMES}" calcMode="spline" keySplines="{BEAT_SPLINES}"/>
  <animate attributeName="y" dur="4.5s" repeatCount="indefinite" values="{beat(15, 105, -1)}" keyTimes="{BEAT_TIMES}" calcMode="spline" keySplines="{BEAT_SPLINES}"/>
  <animate attributeName="width" dur="4.5s" repeatCount="indefinite" values="{beat(40)}" keyTimes="{BEAT_TIMES}" calcMode="spline" keySplines="{BEAT_SPLINES}"/>
  <animate attributeName="height" dur="4.5s" repeatCount="indefinite" values="{beat(30)}" keyTimes="{BEAT_TIMES}" calcMode="spline" keySplines="{BEAT_SPLINES}"/>
</svg>
</g>
</svg>
"""


def main() -> None:
    font_data = embedded_font()
    (ROOT / "assets" / "stack-ai.svg").write_text(render_ai_tiles(), encoding="utf-8")
    for mode, theme in THEMES.items():
        path = ROOT / "assets" / f"hero-{mode}.svg"
        path.write_text(render(theme, font_data), encoding="utf-8")
        print(f"{path.relative_to(ROOT)}: {path.stat().st_size / 1024:.1f} KB")
        cta = ROOT / "assets" / f"cta-{mode}.svg"
        cta.write_text(render_cta(theme, font_data), encoding="utf-8")
        (ROOT / "assets" / f"services-{mode}.svg").write_text(render_services(theme, font_data), encoding="utf-8")
        (ROOT / "assets" / f"status-{mode}.svg").write_text(render_status(theme, font_data), encoding="utf-8")
        links_dir = ROOT / "assets" / "links"
        links_dir.mkdir(exist_ok=True)
        for slug, label, kind in LINKS:
            (links_dir / f"{slug}-{mode}.svg").write_text(render_link(label, kind, theme, font_data), encoding="utf-8")


if __name__ == "__main__":
    main()
