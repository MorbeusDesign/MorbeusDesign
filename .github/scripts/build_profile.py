#!/usr/bin/env python3
"""Build the dynamic parts of the MorbeusDesign GitHub profile.

Runs daily in GitHub Actions (see .github/workflows/profile.yml) and writes:

* assets/generated/stats-{light,dark}.svg      activity card (contributions, streaks, repos)
* assets/generated/languages-{light,dark}.svg  language share across owned repositories
* the "latest writing" list in README.md        newest articles from the Medium RSS feed

Standard library only, so the workflow needs no install step. Every network
call fails loudly: if GitHub or Medium is unreachable, the job fails and the
previously committed files stay in place instead of being overwritten with
empty data.

Environment:
    GH_TOKEN      token for the GraphQL API (GITHUB_TOKEN is enough for public
                  data; a fine-grained PAT with read access to private repos
                  adds their languages and contributions).
    GH_USER       login to report on (default: MorbeusDesign).
    MEDIUM_USER   Medium handle without "@" (default: themorbeus).
    SAMPLE=1      render from built-in sample data, without network access
                  (for local design work on the SVG templates).
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "assets" / "generated"
README = ROOT / "README.md"

GRAPHQL_URL = "https://api.github.com/graphql"
USER_AGENT = "morbeusdesign-profile-builder"

ARTICLE_LIMIT = 5
LANGUAGE_LIMIT = 6
# Markup-only languages say little about engineering work; they are kept, but
# never allowed to push a programming language out of the top list.
LOW_PRIORITY_LANGUAGES = {"HTML", "CSS", "SCSS"}

# Colours follow the Morbeus Dev design system (theme.json palette), mapped to
# GitHub's light and dark canvases so the cards sit naturally on both.
THEMES = {
    "light": {
        "bg": "#ffffff",
        "border": "#d0d7de",
        "title": "#0f172a",
        "text": "#1e293b",
        "muted": "#566579",
        "accent": "#0d9488",
        "accent_soft": "#ccfbf1",
        "track": "#eef2f6",
    },
    "dark": {
        "bg": "#0d1117",
        "border": "#30363d",
        "title": "#f0f6fc",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "accent": "#2dd4bf",
        "accent_soft": "#134e4a",
        "track": "#21262d",
    },
}

FONT_SANS = "'Segoe UI', -apple-system, BlinkMacSystemFont, Helvetica, Arial, sans-serif"
FONT_MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace"


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #


@dataclass
class Stats:
    contributions_year: int
    contributions_total: int
    current_streak: int
    longest_streak: int
    repos: int
    stars: int
    member_since: int
    weekly: list[int]  # contributions per week, oldest first (53 weeks)


@dataclass
class Language:
    name: str
    color: str
    size: int


@dataclass
class Article:
    title: str
    url: str
    published: dt.date


# --------------------------------------------------------------------------- #
# GitHub
# --------------------------------------------------------------------------- #


def graphql(query: str, variables: dict, token: str) -> dict:
    """POST a GraphQL query and return its data, raising on any error."""
    body = json.dumps({"query": query, "variables": variables}).encode()
    request = urllib.request.Request(
        GRAPHQL_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.load(response)
    if payload.get("errors"):
        raise RuntimeError(f"GraphQL error: {payload['errors']}")
    return payload["data"]


PROFILE_QUERY = """
query ($login: String!) {
  user(login: $login) {
    createdAt
    repositories(ownerAffiliations: OWNER, isFork: false, first: 100) {
      totalCount
      nodes {
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}
"""

CALENDAR_QUERY = """
query ($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}
"""


def fetch_calendar(login: str, token: str, start: dt.datetime, end: dt.datetime) -> list[tuple[dt.date, int]]:
    """Return (date, count) pairs for one window of at most a year."""
    data = graphql(
        CALENDAR_QUERY,
        {"login": login, "from": start.isoformat(), "to": end.isoformat()},
        token,
    )
    weeks = data["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    return [
        (dt.date.fromisoformat(day["date"]), day["contributionCount"])
        for week in weeks
        for day in week["contributionDays"]
    ]


def fetch_github(login: str, token: str) -> tuple[Stats, list[Language]]:
    profile = graphql(PROFILE_QUERY, {"login": login}, token)["user"]
    created = dt.datetime.fromisoformat(profile["createdAt"].replace("Z", "+00:00"))
    now = dt.datetime.now(dt.timezone.utc)

    # The contributions API accepts at most one year per request, so walk the
    # account's lifetime year by year to get every day exactly once.
    days: dict[dt.date, int] = {}
    window_start = created
    while window_start < now:
        window_end = min(window_start + dt.timedelta(days=365), now)
        for day, count in fetch_calendar(login, token, window_start, window_end):
            days[day] = count
        window_start = window_end

    today = now.date()
    ordered = sorted(days.items())
    last_year = [count for day, count in ordered if day > today - dt.timedelta(days=365)]

    repos = profile["repositories"]
    stats = Stats(
        contributions_year=sum(last_year),
        contributions_total=sum(days.values()),
        current_streak=current_streak(ordered, today),
        longest_streak=longest_streak(ordered),
        repos=repos["totalCount"],
        stars=sum(node["stargazerCount"] for node in repos["nodes"]),
        member_since=created.year,
        weekly=weekly_totals(ordered, today),
    )
    return stats, aggregate_languages(repos["nodes"])


def current_streak(days: list[tuple[dt.date, int]], today: dt.date) -> int:
    """Consecutive active days up to today. A quiet today does not break it yet."""
    counts = dict(days)
    cursor = today if counts.get(today, 0) else today - dt.timedelta(days=1)
    streak = 0
    while counts.get(cursor, 0) > 0:
        streak += 1
        cursor -= dt.timedelta(days=1)
    return streak


def longest_streak(days: list[tuple[dt.date, int]]) -> int:
    """Longest run of consecutive active days. Expects days sorted by date."""
    best = run = 0
    previous: dt.date | None = None
    for day, count in days:
        contiguous = previous is not None and day - previous == dt.timedelta(days=1)
        run = (run + 1 if contiguous else 1) if count else 0
        best = max(best, run)
        previous = day
    return best


def weekly_totals(days: list[tuple[dt.date, int]], today: dt.date, weeks: int = 53) -> list[int]:
    totals = [0] * weeks
    for day, count in days:
        age = (today - day).days // 7
        if 0 <= age < weeks:
            totals[weeks - 1 - age] += count
    return totals


def aggregate_languages(repos: list[dict]) -> list[Language]:
    merged: dict[str, Language] = {}
    for repo in repos:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            entry = merged.setdefault(name, Language(name, edge["node"]["color"] or "#8b949e", 0))
            entry.size += edge["size"]
    ranked = sorted(
        merged.values(),
        key=lambda lang: (lang.name in LOW_PRIORITY_LANGUAGES, -lang.size),
    )
    top = ranked[:LANGUAGE_LIMIT]
    return sorted(top, key=lambda lang: -lang.size)


# --------------------------------------------------------------------------- #
# Medium
# --------------------------------------------------------------------------- #


def fetch_articles(handle: str) -> list[Article]:
    request = urllib.request.Request(
        f"https://medium.com/feed/@{handle}", headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        root = ET.fromstring(response.read())

    articles = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").split("?")[0]  # drop RSS tracking params
        published = dt.datetime.strptime(item.findtext("pubDate"), "%a, %d %b %Y %H:%M:%S %Z").date()
        if title and link:
            articles.append(Article(title, link, published))
    if not articles:
        raise RuntimeError("Medium feed returned no articles")
    return articles[:ARTICLE_LIMIT]


def update_readme(articles: list[Article]) -> None:
    lines = [
        f"- [{article.title}]({article.url}) <sub>· {article.published:%b %Y}</sub>"
        for article in articles
    ]
    block = "<!-- ARTICLES:START -->\n" + "\n".join(lines) + "\n<!-- ARTICLES:END -->"
    text = README.read_text(encoding="utf-8")
    updated, found = re.subn(
        r"<!-- ARTICLES:START -->.*?<!-- ARTICLES:END -->", block, text, flags=re.S
    )
    if not found:
        raise RuntimeError("README.md has no ARTICLES markers")
    README.write_text(updated, encoding="utf-8")


# --------------------------------------------------------------------------- #
# SVG rendering
# --------------------------------------------------------------------------- #


def svg_document(width: int, height: int, label: str, theme: dict, body: str) -> str:
    # CSS animations work in SVGs that GitHub serves as images: elements fade
    # in one after another, bars grow from the baseline. Motion is disabled
    # for visitors who ask for reduced motion.
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(label)}">
<title>{html.escape(label)}</title>
<style>
  .title {{ font: 600 15px {FONT_SANS}; fill: {theme['title']}; }}
  .label {{ font: 400 12px {FONT_SANS}; fill: {theme['muted']}; }}
  .value {{ font: 600 22px {FONT_MONO}; fill: {theme['text']}; }}
  .small {{ font: 400 11px {FONT_SANS}; fill: {theme['muted']}; }}
  .lang  {{ font: 500 12px {FONT_SANS}; fill: {theme['text']}; }}
  .fade  {{ opacity: 0; animation: fade .6s ease-out forwards; }}
  .grow  {{ transform-box: fill-box; transform-origin: bottom; transform: scaleY(0); animation: grow .8s cubic-bezier(.2,.7,.2,1) forwards; }}
  .slide {{ transform-box: fill-box; transform-origin: left; transform: scaleX(0); animation: slide .9s cubic-bezier(.2,.7,.2,1) forwards; }}
  @keyframes fade  {{ to {{ opacity: 1; }} }}
  @keyframes grow  {{ to {{ transform: scaleY(1); }} }}
  @keyframes slide {{ to {{ transform: scaleX(1); }} }}
  @media (prefers-reduced-motion: reduce) {{
    .fade, .grow, .slide {{ animation: none; opacity: 1; transform: none; }}
  }}
</style>
<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="10" fill="{theme['bg']}" stroke="{theme['border']}"/>
{body}
</svg>
"""


def render_stats(stats: Stats, theme: dict) -> str:
    width, height = 495, 205
    metrics = [
        (f"{stats.contributions_year:,}", "last 12 months"),
        (f"{stats.contributions_total:,}", f"since {stats.member_since}"),
        (f"{stats.current_streak} d", "current streak"),
        (f"{stats.longest_streak} d", "longest streak"),
    ]
    parts = [f'<text class="title fade" x="24" y="36">Contributions</text>']
    parts.append(
        f'<text class="small fade" x="{width - 24}" y="36" text-anchor="end">'
        f"{stats.repos} repositories · {stats.stars} stars</text>"
    )

    for index, (value, label) in enumerate(metrics):
        x = 24 + (index % 2) * 120
        y = 78 + (index // 2) * 58
        delay = 0.1 + index * 0.08
        parts.append(
            f'<g class="fade" style="animation-delay:{delay:.2f}s">'
            f'<text class="value" x="{x}" y="{y}">{value}</text>'
            f'<text class="label" x="{x}" y="{y + 18}">{html.escape(label)}</text></g>'
        )

    # Weekly contribution bars for the last year, right-hand side.
    chart_x, chart_y, chart_w, chart_h = 272, 58, 199, 110
    peak = max(stats.weekly) or 1
    bar_gap = 1
    bar_w = (chart_w - bar_gap * (len(stats.weekly) - 1)) / len(stats.weekly)
    for index, count in enumerate(stats.weekly):
        bar_h = max(2.0, chart_h * count / peak)
        x = chart_x + index * (bar_w + bar_gap)
        color = theme["accent"] if count else theme["track"]
        delay = 0.3 + index * 0.012
        parts.append(
            f'<rect class="grow" style="animation-delay:{delay:.3f}s" x="{x:.2f}" '
            f'y="{chart_y + chart_h - bar_h:.2f}" width="{bar_w:.2f}" height="{bar_h:.2f}" '
            f'rx="1" fill="{color}"/>'
        )
    parts.append(
        f'<text class="small fade" style="animation-delay:.9s" x="{chart_x}" y="{chart_y + chart_h + 20}">'
        f"52 weeks</text>"
    )
    parts.append(
        f'<text class="small fade" style="animation-delay:.9s" x="{chart_x + chart_w}" '
        f'y="{chart_y + chart_h + 20}" text-anchor="end">peak {peak}/week</text>'
    )
    label = (
        f"GitHub activity: {stats.contributions_year} contributions in the last 12 months, "
        f"current streak {stats.current_streak} days, longest streak {stats.longest_streak} days"
    )
    return svg_document(width, height, label, theme, "\n".join(parts))


def render_languages(languages: list[Language], theme: dict) -> str:
    width, height = 495, 205
    total = sum(lang.size for lang in languages) or 1
    parts = [f'<text class="title fade" x="24" y="36">Languages in my repositories</text>']

    # One stacked bar, segments slide in from the left.
    bar_x, bar_y, bar_w, bar_h = 24, 56, width - 48, 10
    parts.append(f'<rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="5" fill="{theme["track"]}"/>')
    parts.append(f'<clipPath id="bar"><rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="5"/></clipPath>')
    parts.append('<g clip-path="url(#bar)">')
    offset = 0.0
    for index, lang in enumerate(languages):
        segment = bar_w * lang.size / total
        parts.append(
            f'<rect class="slide" style="animation-delay:{0.15 + index * 0.1:.2f}s" '
            f'x="{bar_x + offset:.2f}" y="{bar_y}" width="{segment + 0.5:.2f}" height="{bar_h}" fill="{lang.color}"/>'
        )
        offset += segment
    parts.append("</g>")

    # Legend in two columns.
    for index, lang in enumerate(languages):
        x = 24 + (index % 2) * 230
        y = 98 + (index // 2) * 30
        share = 100 * lang.size / total
        delay = 0.4 + index * 0.08
        parts.append(
            f'<g class="fade" style="animation-delay:{delay:.2f}s">'
            f'<circle cx="{x + 5}" cy="{y - 4}" r="5" fill="{lang.color}"/>'
            f'<text class="lang" x="{x + 18}" y="{y}">{html.escape(lang.name)}</text>'
            f'<text class="label" x="{x + 200}" y="{y}" text-anchor="end">{share:.1f}%</text></g>'
        )
    label = "Languages: " + ", ".join(f"{lang.name} {100 * lang.size / total:.0f}%" for lang in languages)
    return svg_document(width, height, label, theme, "\n".join(parts))


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #


def sample_data() -> tuple[Stats, list[Language]]:
    weekly = [((i * 7) % 11) * (1 if i % 5 else 0) for i in range(53)]
    stats = Stats(612, 1840, 9, 31, 9, 6, 2019, weekly)
    languages = [
        Language("PHP", "#4F5D95", 52000),
        Language("JavaScript", "#f1e05a", 41000),
        Language("Python", "#3572A5", 23000),
        Language("CSS", "#663399", 18000),
        Language("HTML", "#e34c26", 9000),
    ]
    return stats, languages


def main() -> int:
    login = os.environ.get("GH_USER", "MorbeusDesign")
    if os.environ.get("SAMPLE") == "1":
        stats, languages = sample_data()
    else:
        token = os.environ.get("GH_TOKEN")
        if not token:
            print("GH_TOKEN is not set", file=sys.stderr)
            return 1
        stats, languages = fetch_github(login, token)
        update_readme(fetch_articles(os.environ.get("MEDIUM_USER", "themorbeus")))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for mode, theme in THEMES.items():
        (OUT_DIR / f"stats-{mode}.svg").write_text(render_stats(stats, theme), encoding="utf-8")
        (OUT_DIR / f"languages-{mode}.svg").write_text(render_languages(languages, theme), encoding="utf-8")
    print(f"Rendered cards for {login}: {stats.contributions_year} contributions in the last year")
    return 0


if __name__ == "__main__":
    sys.exit(main())
