#!/usr/bin/env python3
"""Generate a deterministic SVG of all owned public repos' language bytes."""
import hashlib
import html
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

API = "https://api.github.com"
OUTPUT = Path(__file__).resolve().parents[1] / "assets" / "language-analytics.svg"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
# Common GitHub Linguist colors; unlisted languages get a stable fallback.
COLORS = {
    "C": "#555555", "C++": "#f34b7d", "C#": "#178600", "Java": "#b07219",
    "Python": "#3572A5", "JavaScript": "#f1e05a", "TypeScript": "#3178c6",
    "HTML": "#e34c26", "CSS": "#563d7c", "PHP": "#4F5D95", "Shell": "#89e051",
    "Rust": "#dea584", "Go": "#00ADD8", "Ruby": "#701516", "Kotlin": "#A97BFF",
    "Swift": "#F05138", "Dart": "#00B4AB", "PowerShell": "#012456", "Lua": "#000080",
    "Vue": "#41b883", "SCSS": "#c6538c", "Svelte": "#ff3e00", "SQL": "#e38c00",
    "Dockerfile": "#384d54", "Makefile": "#427819", "Jupyter Notebook": "#DA5B0B",
    "Batchfile": "#C1F12E", "Assembly": "#6E4C13", "R": "#198CE7",
}
PALETTE = ("#8b949e", "#a5d6ff", "#d2a8ff", "#7ee787", "#ffa657", "#f778ba", "#79c0ff")


def api_json(path):
    """Read a public GitHub API endpoint; retry transient failures only."""
    url = API + path
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "profile-language-analytics"}
    if TOKEN:
        headers["Authorization"] = "Bearer " + TOKEN
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers=headers), timeout=30) as response:
                return json.load(response), response.headers.get("Link", "")
        except HTTPError as exc:
            if exc.code in (403, 429) and (exc.headers.get("X-RateLimit-Remaining") == "0" or exc.headers.get("Retry-After") or exc.code == 429):
                raise RuntimeError(f"GitHub rate limit reached (HTTP {exc.code}); try again later.") from None
            if exc.code not in (500, 502, 503, 504) or attempt == 2:
                raise RuntimeError(f"GitHub API HTTP {exc.code}: {path}") from None
        except (URLError, TimeoutError) as exc:
            if attempt == 2:
                raise RuntimeError(f"GitHub API unavailable: {path}") from exc
        time.sleep(2 ** attempt)
    raise RuntimeError("Unexpected retry failure")


def repositories(owner, fetch=api_json):
    path = f"/users/{quote(owner, safe='')}/repos?type=owner&sort=full_name&per_page=100"
    seen = set()
    visited = set()
    while path:
        if path in visited:
            raise ValueError("Repeated pagination link")
        visited.add(path)
        page, link = fetch(path)
        if not isinstance(page, list):
            raise ValueError("Unexpected repository API response")
        for repo in page:
            if repo["id"] in seen or repo["private"] or repo["owner"]["login"].lower() != owner.lower():
                continue
            seen.add(repo["id"])
            yield repo
        match = re.search(r'<([^>]+)>\s*;\s*rel="next"', link)
        if not match:
            break
        next_url = urlsplit(match.group(1))
        if next_url.scheme != "https" or next_url.netloc != "api.github.com":
            raise ValueError("Unexpected pagination host")
        path = next_url.path + ("?" + next_url.query if next_url.query else "")


def collect(owner, fetch=api_json):
    totals = Counter()
    originals = forks = 0
    for repo in repositories(owner, fetch):
        name = quote(repo["name"], safe="")
        data, _ = fetch(f"/repos/{quote(owner, safe='')}/{name}/languages")
        if not isinstance(data, dict) or any(not isinstance(k, str) or type(v) is not int or v < 0 for k, v in data.items()):
            raise ValueError(f"Invalid language data for {repo['name']}")
        totals.update({k: v for k, v in data.items() if v > 0})
        if repo["fork"]:
            forks += 1
        else:
            originals += 1
    return totals, originals, forks


def color(name):
    return COLORS.get(name, PALETTE[int(hashlib.sha256(name.encode()).hexdigest()[:8], 16) % len(PALETTE)])


def render(totals, originals, forks, pending=False):
    rows = sorted(((n, v) for n, v in totals.items() if v > 0), key=lambda p: (-p[1], p[0].casefold(), p[0]))
    total = sum(v for _, v in rows)
    height = 104 + max(1, len(rows)) * 49
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="720" height="{height}" viewBox="0 0 720 {height}" role="img" aria-labelledby="title desc">',
           '<title id="title">Language Analytics</title>',
           '<desc id="desc">Code byte distribution across owned public original and forked repositories.</desc>',
           f'<rect x="1" y="1" width="718" height="{height-2}" rx="14" fill="#0d1117" stroke="#30363d"/>',
           '<g font-family="system-ui,Segoe UI,Arial,sans-serif">',
           '<text x="28" y="34" font-size="18" font-weight="600" fill="#f0f6fc">Repository languages</text>',
           f'<text x="28" y="56" font-size="12" fill="#9da7b3">{originals} original  /  {forks} forked  /  {len(rows)} languages</text>' if not pending else '<text x="28" y="56" font-size="12" fill="#9da7b3">Awaiting first successful workflow run</text>',
           '<path d="M28 71H692" stroke="#30363d"/>']
    if not rows:
        message = "Run the Language Analytics workflow to load live data." if pending else "No language bytes reported by GitHub."
        out.append(f'<text x="28" y="108" font-size="14" fill="#9da7b3">{message}</text>')
    for i, (name, size) in enumerate(rows):
        y = 96 + i * 49
        percent = 100 * size / total
        label = "&lt;0.01%" if percent < 0.01 else f"{percent:.2f}%"
        safe_name = html.escape(name)
        tint = color(name)
        width = 664 * size / total
        out += [f'<circle cx="33" cy="{y-4}" r="5" fill="{tint}"/>',
                f'<text x="46" y="{y}" font-size="14" fill="#e6edf3">{safe_name}</text>',
                f'<text x="692" y="{y}" text-anchor="end" font-size="13" fill="#b1bac4">{label}</text>',
                f'<rect x="28" y="{y+10}" width="664" height="7" rx="3.5" fill="#21262d"/>',
                f'<rect x="28" y="{y+10}" width="{width:.6f}" height="7" rx="{min(3.5, width/2):.6f}" fill="{tint}"/>']
    out += ['</g>', '</svg>']
    return "\n".join(out) + "\n"


def main():
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER") or (sys.argv[1] if len(sys.argv) > 1 else "")
    if not owner or not re.fullmatch(r"[A-Za-z0-9-]+", owner):
        raise SystemExit("Set GITHUB_REPOSITORY_OWNER or pass a GitHub username.")
    totals, originals, forks = collect(owner)
    svg = render(totals, originals, forks)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != svg:
        tmp = OUTPUT.with_suffix(".svg.tmp")
        tmp.write_text(svg, encoding="utf-8")
        tmp.replace(OUTPUT)
    print(f"Scanned {originals} original and {forks} forked repos; {len(totals)} languages.")


if __name__ == "__main__":
    main()
