#!/usr/bin/env python3
"""Build the dynamic parts of the MorbeusDesign GitHub profile.

Runs daily in GitHub Actions (see .github/workflows/profile.yml) and writes:

* assets/generated/activity-{light,dark}.svg  activity panel: contributions, streaks,
                                              a year heatmap and the language mix
* the "latest writing" list in README.md       newest articles from the Medium RSS feed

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
        "bg_alt": "#f8fafc",
        "border": "#d0d7de",
        "title": "#0f172a",
        "text": "#1e293b",
        "muted": "#566579",
        "accent": "#0f766e",
        "accent_2": "#0369a1",
        "glow": "#2dd4bf",
        "glow_opacity": "0.16",
        "track": "#eef2f6",
        # Heatmap levels: empty, then four steps of the teal scale.
        "levels": ["#eef2f6", "#99f6e4", "#2dd4bf", "#0d9488", "#115e59"],
    },
    "dark": {
        "bg": "#0d1117",
        "bg_alt": "#111823",
        "border": "#30363d",
        "title": "#f0f6fc",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "accent": "#2dd4bf",
        "accent_2": "#38bdf8",
        "glow": "#14b8a6",
        "glow_opacity": "0.22",
        "track": "#1c2430",
        "levels": ["#1c2430", "#134e4a", "#0f766e", "#14b8a6", "#5eead4"],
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
    grid: list[list[int]]  # 53 week columns x 7 days (Sun..Sat), -1 = future
    grid_start: dt.date  # Sunday of the first column


@dataclass
class RepoActivity:
    name: str  # "owner/repo", or "" for a private repository
    commits: int


@dataclass
class Breakdown:
    """What the last 12 months of contributions were made of."""
    commits: int
    pull_requests: int
    issues: int
    reviews: int
    new_repos: int
    repos: list[RepoActivity]  # most commits first
    private_repos: int  # repositories with commits that stay unnamed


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


BREAKDOWN_QUERY = """
query ($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalPullRequestReviewContributions
      totalRepositoryContributions
      commitContributionsByRepository(maxRepositories: 25) {
        repository { nameWithOwner isPrivate }
        contributions { totalCount }
      }
    }
  }
}
"""


def fetch_breakdown(login: str, token: str, start: dt.datetime, end: dt.datetime) -> Breakdown:
    data = graphql(
        BREAKDOWN_QUERY,
        {"login": login, "from": start.isoformat(), "to": end.isoformat()},
        token,
    )["user"]["contributionsCollection"]
    repos = sorted(
        (
            # Private repositories are counted but never named on the public panel.
            RepoActivity("" if item["repository"]["isPrivate"] else item["repository"]["nameWithOwner"],
                         item["contributions"]["totalCount"])
            for item in data["commitContributionsByRepository"]
        ),
        key=lambda repo: repo.commits,
        reverse=True,
    )
    return Breakdown(
        commits=data["totalCommitContributions"],
        pull_requests=data["totalPullRequestContributions"],
        issues=data["totalIssueContributions"],
        reviews=data["totalPullRequestReviewContributions"],
        new_repos=data["totalRepositoryContributions"],
        repos=repos,
        private_repos=sum(1 for repo in repos if not repo.name),
    )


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


def fetch_github(login: str, token: str) -> tuple[Stats, list[Language], Breakdown]:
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

    grid_start, grid = calendar_grid(dict(ordered), today)
    repos = profile["repositories"]
    stats = Stats(
        contributions_year=sum(last_year),
        contributions_total=sum(days.values()),
        current_streak=current_streak(ordered, today),
        longest_streak=longest_streak(ordered),
        repos=repos["totalCount"],
        stars=sum(node["stargazerCount"] for node in repos["nodes"]),
        member_since=created.year,
        grid=grid,
        grid_start=grid_start,
    )
    breakdown = fetch_breakdown(login, token, now - dt.timedelta(days=365), now)
    return stats, aggregate_languages(repos["nodes"]), breakdown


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


def calendar_grid(counts: dict[dt.date, int], today: dt.date, weeks: int = 53) -> tuple[dt.date, list[list[int]]]:
    """Lay the last year out like GitHub's graph: one column per week, Sunday on top."""
    last_sunday = today - dt.timedelta(days=(today.weekday() + 1) % 7)
    start = last_sunday - dt.timedelta(weeks=weeks - 1)
    grid = []
    for week in range(weeks):
        column = []
        for weekday in range(7):
            day = start + dt.timedelta(days=week * 7 + weekday)
            column.append(-1 if day > today else counts.get(day, 0))
        grid.append(column)
    return start, grid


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
    total = sum(lang.size for lang in ranked) or 1
    # Hide traces that would read as "0%" in the legend.
    top = [lang for lang in ranked if lang.size / total >= 0.005][:LANGUAGE_LIMIT]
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


def plural(count: int, word: str) -> str:
    if count == 1:
        return word
    if word.endswith("y") and word[-2] not in "aeiou":
        return f"{word[:-1]}ies"
    return f"{word}s"


def heat_level(count: int, peak: int) -> int:
    """Map a day's count to one of five levels, relative to the year's busiest day."""
    if count <= 0:
        return 0
    return min(4, 1 + int(3 * count / max(peak, 1)))


def render_activity(stats: Stats, languages: list[Language], breakdown: Breakdown, theme: dict, updated: dt.date) -> str:
    """One full-width panel: headline numbers, a year heatmap and the language mix.

    Motion (CSS keyframes work inside SVGs that GitHub serves as images):
    numbers rise in, the heatmap reveals column by column like a wave, the
    language bar slides open and a status dot pulses. Everything is static
    for visitors who prefer reduced motion.
    """
    width, height = 900, 600
    pad = 40
    sans, mono = FONT_SANS, FONT_MONO

    style = f"""
  .eyebrow {{ font: 600 11px {sans}; letter-spacing: .14em; fill: {theme['accent']}; }}
  .title   {{ font: 600 22px {sans}; fill: {theme['title']}; }}
  .meta    {{ font: 400 12px {sans}; fill: {theme['muted']}; }}
  .value   {{ font: 700 34px {mono}; fill: url(#ink); }}
  .unit    {{ font: 600 16px {mono}; fill: {theme['muted']}; }}
  .label   {{ font: 400 12.5px {sans}; fill: {theme['muted']}; }}
  .month   {{ font: 400 10.5px {sans}; fill: {theme['muted']}; }}
  .section {{ font: 600 11px {sans}; letter-spacing: .12em; fill: {theme['muted']}; }}
  .row     {{ font: 500 13px {sans}; fill: {theme['text']}; }}
  .count   {{ font: 600 13px {mono}; fill: {theme['text']}; }}
  .lang    {{ font: 500 12.5px {sans}; fill: {theme['text']}; }}
  .rise    {{ opacity: 0; animation: rise .7s cubic-bezier(.2,.7,.2,1) forwards; }}
  .cell    {{ opacity: 0; animation: pop .45s ease-out forwards; }}
  .slide   {{ transform-box: fill-box; transform-origin: left; transform: scaleX(0); animation: slide 1s cubic-bezier(.2,.7,.2,1) forwards; }}
  .pulse   {{ transform-box: fill-box; transform-origin: center; animation: pulse 2.4s ease-out infinite; }}
  @keyframes rise  {{ from {{ opacity: 0; transform: translateY(8px); }} to {{ opacity: 1; transform: none; }} }}
  @keyframes pop   {{ to {{ opacity: 1; }} }}
  @keyframes slide {{ to {{ transform: scaleX(1); }} }}
  @keyframes pulse {{ 0% {{ transform: scale(1); opacity: .55; }} 70%, 100% {{ transform: scale(3); opacity: 0; }} }}
  @media (prefers-reduced-motion: reduce) {{
    .rise, .cell, .slide, .pulse {{ animation: none; opacity: 1; transform: none; }}
    .pulse {{ opacity: 0; }}
  }}"""

    parts = [
        "<defs>",
        f'<linearGradient id="ink" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{theme["accent"]}"/><stop offset="1" stop-color="{theme["accent_2"]}"/></linearGradient>',
        f'<radialGradient id="glow" cx="0" cy="0" r="1"><stop offset="0" stop-color="{theme["glow"]}" stop-opacity="{theme["glow_opacity"]}"/><stop offset="1" stop-color="{theme["glow"]}" stop-opacity="0"/></radialGradient>',
        f'<clipPath id="card"><rect x="1" y="1" width="{width - 2}" height="{height - 2}" rx="14"/></clipPath>',
        f'<clipPath id="bar"><rect x="{pad}" y="{height - 64}" width="{width - 2 * pad}" height="8" rx="4"/></clipPath>',
        "</defs>",
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="14" fill="{theme["bg"]}" stroke="{theme["border"]}"/>',
        f'<g clip-path="url(#card)"><ellipse cx="60" cy="0" rx="520" ry="300" fill="url(#glow)"/></g>',
    ]

    # Header.
    parts.append(f'<text class="eyebrow rise" x="{pad}" y="46">GITHUB · LAST 12 MONTHS</text>')
    parts.append(f'<text class="title rise" style="animation-delay:.05s" x="{pad}" y="76">Contribution activity</text>')
    status_x = width - pad
    parts.append(
        f'<g class="rise" style="animation-delay:.1s">'
        f'<circle class="pulse" cx="{status_x - 134}" cy="42" r="4" fill="{theme["accent"]}"/>'
        f'<circle cx="{status_x - 134}" cy="42" r="4" fill="{theme["accent"]}"/>'
        f'<text class="meta" x="{status_x}" y="46" text-anchor="end">updated {updated:%d %b %Y}</text></g>'
    )

    # Headline numbers.
    metrics = [
        (f"{stats.contributions_year:,}", "", "contributions"),
        (f"{stats.contributions_total:,}", "", f"since joining in {stats.member_since}"),
        (str(stats.current_streak), plural(stats.current_streak, "day"), "current streak"),
        (str(stats.longest_streak), plural(stats.longest_streak, "day"), "longest streak"),
    ]
    column = (width - 2 * pad) / len(metrics)
    for index, (value, unit, label) in enumerate(metrics):
        x = pad + index * column
        delay = 0.15 + index * 0.09
        unit_svg = (
            f'<text class="unit" x="{x + 22 * len(value) + 6}" y="138">{unit}</text>' if unit else ""
        )
        parts.append(
            f'<g class="rise" style="animation-delay:{delay:.2f}s">'
            f'<text class="value" x="{x}" y="138">{value}</text>{unit_svg}'
            f'<text class="label" x="{x}" y="160">{html.escape(label)}</text></g>'
        )

    # Heatmap: 53 columns x 7 rows.
    cell, gap = 12, 3.2
    grid_w = len(stats.grid) * (cell + gap) - gap
    gx = (width - grid_w) / 2
    gy = 206
    peak = max((c for week in stats.grid for c in week), default=0)
    # Month labels sit on the first week of each month; a label that would
    # collide with the next one (the partial month at the left edge) is dropped.
    starts = [
        w for w in range(len(stats.grid))
        if w == 0 or (stats.grid_start + dt.timedelta(weeks=w)).month
        != (stats.grid_start + dt.timedelta(weeks=w - 1)).month
    ]
    labels = [w for i, w in enumerate(starts) if i + 1 == len(starts) or starts[i + 1] - w >= 3]
    for w in labels:
        if w < len(stats.grid) - 2:
            month = stats.grid_start + dt.timedelta(weeks=w)
            parts.append(
                f'<text class="month rise" style="animation-delay:.3s" x="{gx + w * (cell + gap):.1f}" '
                f'y="{gy - 9}">{month:%b}</text>'
            )
    for w, week in enumerate(stats.grid):
        x = gx + w * (cell + gap)
        for d, count in enumerate(week):
            if count < 0:
                continue
            delay = 0.35 + w * 0.018 + d * 0.012
            parts.append(
                f'<rect class="cell" style="animation-delay:{delay:.3f}s" x="{x:.1f}" y="{gy + d * (cell + gap):.1f}" '
                f'width="{cell}" height="{cell}" rx="3" fill="{theme["levels"][heat_level(count, peak)]}"/>'
            )

    # Heatmap legend.
    legend_y = gy + 7 * (cell + gap) + 12
    lx = width - pad - 5 * (cell + 3) - 34
    parts.append(f'<g class="rise" style="animation-delay:1.2s"><text class="month" x="{lx - 8}" y="{legend_y + 10}" text-anchor="end">less</text>')
    for level, color in enumerate(theme["levels"]):
        parts.append(f'<rect x="{lx + level * (cell + 3)}" y="{legend_y}" width="{cell}" height="{cell}" rx="3" fill="{color}"/>')
    parts.append(f'<text class="month" x="{lx + 5 * (cell + 3) + 4}" y="{legend_y + 10}">more</text></g>')
    parts.append(
        f'<text class="month rise" style="animation-delay:1.2s" x="{gx}" y="{legend_y + 10}">'
        f"{stats.repos} repositories · {stats.stars} stars</text>"
    )

    # Breakdown: contribution types on the left, busiest repositories on the right.
    top = legend_y + 50
    half = (width - 2 * pad - 48) / 2
    parts.append(f'<line x1="{pad}" y1="{top - 26}" x2="{width - pad}" y2="{top - 26}" stroke="{theme["border"]}"/>')
    parts.append(f'<text class="section rise" style="animation-delay:1.3s" x="{pad}" y="{top}">CONTRIBUTION MIX</text>')
    kinds = [
        ("Commits", breakdown.commits),
        ("Pull requests", breakdown.pull_requests),
        ("Issues", breakdown.issues),
        ("Code reviews", breakdown.reviews),
    ]
    peak_kind = max((count for _, count in kinds), default=0) or 1
    track_x, track_w = pad + 112, half - 112 - 44
    for index, (name, count) in enumerate(kinds):
        y = top + 26 + index * 26
        bar = track_w * count / peak_kind
        parts.append(
            f'<g class="rise" style="animation-delay:{1.35 + index * 0.06:.2f}s">'
            f'<text class="row" x="{pad}" y="{y + 4}">{name}</text>'
            f'<rect x="{track_x}" y="{y - 4}" width="{track_w:.1f}" height="6" rx="3" fill="{theme["track"]}"/>'
            + (f'<rect class="slide" style="animation-delay:{1.45 + index * 0.08:.2f}s" x="{track_x}" y="{y - 4}" '
               f'width="{max(bar, 6):.1f}" height="6" rx="3" fill="url(#ink)"/>' if count else "")
            + f'<text class="count" x="{pad + half}" y="{y + 4}" text-anchor="end">{count}</text></g>'
        )

    rx0 = pad + half + 48
    parts.append(f'<text class="section rise" style="animation-delay:1.3s" x="{rx0}" y="{top}">COMMITS BY REPOSITORY</text>')
    shown = [repo for repo in breakdown.repos if repo.name][:3]
    private_commits = sum(repo.commits for repo in breakdown.repos if not repo.name)
    # Every repository is the user's own, so the owner prefix adds nothing.
    rows = [(repo.name.split("/", 1)[-1], repo.commits) for repo in shown]
    if breakdown.private_repos:
        rows.append((f"{breakdown.private_repos} private {plural(breakdown.private_repos, 'repository')}", private_commits))
    rows = sorted(rows, key=lambda row: row[1], reverse=True)[:4]
    peak_repo = max((commits for _, commits in rows), default=0) or 1
    for index, (name, commits) in enumerate(rows):
        y = top + 26 + index * 26
        bar = (half - 236 - 40) * commits / peak_repo
        parts.append(
            f'<g class="rise" style="animation-delay:{1.4 + index * 0.06:.2f}s">'
            f'<text class="row" x="{rx0}" y="{y + 4}">{html.escape(name)}</text>'
            f'<rect x="{rx0 + 236}" y="{y - 4}" width="{half - 236 - 40:.1f}" height="6" rx="3" fill="{theme["track"]}"/>'
            f'<rect class="slide" style="animation-delay:{1.5 + index * 0.08:.2f}s" x="{rx0 + 236}" y="{y - 4}" '
            f'width="{max(bar, 6):.1f}" height="6" rx="3" fill="{theme["levels"][3]}"/>'
            f'<text class="count" x="{width - pad}" y="{y + 4}" text-anchor="end">{commits}</text></g>'
        )
    if breakdown.new_repos:
        parts.append(
            f'<text class="month rise" style="animation-delay:1.7s" x="{rx0}" y="{top + 26 + 4 * 26 + 2}">'
            f'{breakdown.new_repos} new {plural(breakdown.new_repos, "repository")} created this year</text>'
        )

    # Language mix.
    total = sum(lang.size for lang in languages) or 1
    bar_y = height - 64
    parts.append(f'<rect x="{pad}" y="{bar_y}" width="{width - 2 * pad}" height="8" rx="4" fill="{theme["track"]}"/>')
    parts.append('<g clip-path="url(#bar)">')
    offset = 0.0
    for index, lang in enumerate(languages):
        segment = (width - 2 * pad) * lang.size / total
        parts.append(
            f'<rect class="slide" style="animation-delay:{1.0 + index * 0.08:.2f}s" x="{pad + offset:.1f}" y="{bar_y}" '
            f'width="{segment + 0.5:.1f}" height="8" fill="{lang.color}"/>'
        )
        offset += segment
    parts.append("</g>")
    lx = pad
    for index, lang in enumerate(languages):
        share = 100 * lang.size / total
        text = f"{lang.name} {share:.0f}%"
        parts.append(
            f'<g class="rise" style="animation-delay:{1.2 + index * 0.06:.2f}s">'
            f'<circle cx="{lx + 4}" cy="{bar_y + 30}" r="4" fill="{lang.color}"/>'
            f'<text class="lang" x="{lx + 14}" y="{bar_y + 34}">{html.escape(text)}</text></g>'
        )
        lx += 30 + 7.2 * len(text)

    label = (
        f"GitHub activity: {stats.contributions_year} contributions in the last 12 months, "
        f"current streak {stats.current_streak} {plural(stats.current_streak, 'day')}, "
        f"longest streak {stats.longest_streak} {plural(stats.longest_streak, 'day')}. Languages: "
        + ", ".join(f"{lang.name} {100 * lang.size / total:.0f}%" for lang in languages)
        + f". {breakdown.commits} commits, {breakdown.pull_requests} pull requests, "
        f"{breakdown.issues} issues, {breakdown.reviews} code reviews."
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(label)}">\n'
        f"<title>{html.escape(label)}</title>\n<style>{style}\n</style>\n" + "\n".join(parts) + "\n</svg>\n"
    )


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #


def sample_data() -> tuple[Stats, list[Language], Breakdown]:
    today = dt.date.today()
    counts = {
        today - dt.timedelta(days=offset): (offset * 7) % 9 if (offset // 9) % 4 else 0
        for offset in range(400)
    }
    start, grid = calendar_grid(counts, today)
    stats = Stats(612, 1840, 9, 31, 9, 6, 2019, grid, start)
    languages = [
        Language("PHP", "#4F5D95", 52000),
        Language("JavaScript", "#f1e05a", 41000),
        Language("Python", "#3572A5", 23000),
        Language("CSS", "#663399", 18000),
        Language("HTML", "#e34c26", 9000),
    ]
    breakdown = Breakdown(
        commits=67, pull_requests=21, issues=1, reviews=0, new_repos=4,
        repos=[RepoActivity("MorbeusDesign/morbeus-devtools", 26), RepoActivity("", 17),
               RepoActivity("MorbeusDesign/MorbeusDesign", 9), RepoActivity("", 4)],
        private_repos=2,
    )
    return stats, languages, breakdown


def main() -> int:
    login = os.environ.get("GH_USER", "MorbeusDesign")
    if os.environ.get("SAMPLE") == "1":
        stats, languages, breakdown = sample_data()
    else:
        token = os.environ.get("GH_TOKEN")
        if not token:
            print("GH_TOKEN is not set", file=sys.stderr)
            return 1
        stats, languages, breakdown = fetch_github(login, token)
        update_readme(fetch_articles(os.environ.get("MEDIUM_USER", "themorbeus")))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    today = dt.date.today()
    for mode, theme in THEMES.items():
        svg = render_activity(stats, languages, breakdown, theme, today)
        (OUT_DIR / f"activity-{mode}.svg").write_text(svg, encoding="utf-8")
    print(f"Rendered activity panel for {login}: {stats.contributions_year} contributions in the last year")
    return 0


if __name__ == "__main__":
    sys.exit(main())
