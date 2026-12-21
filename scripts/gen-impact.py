#!/usr/bin/env python3
"""Regenerate the Adoption block of README.md from the npm, Hugging Face and GitHub APIs.

Everything between ``<!-- impact:start -->`` and ``<!-- impact:end -->`` is rewritten.
The script refuses to write if any API call fails, so a rate limit or an outage can
never replace real figures with zeroes or empty rows.

    python3 scripts/gen-impact.py [--dry-run]

Standard library only, so the daily job needs nothing but python3.
Set GITHUB_TOKEN to raise the GitHub rate limit (the Actions job already does).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"

NPM_USER = "dobriclilujun"
HF_USER = "Volavion"
GH_LOGIN = "DobricLilujun"

MARK_START = "<!-- impact:start -->"
MARK_END = "<!-- impact:end -->"
BANNER = (
    "<!-- The block between impact:start and impact:end is regenerated daily by\n"
    "     .github/workflows/refresh-impact.yml (scripts/gen-impact.py). Do not hand-edit. -->"
)

class FetchError(RuntimeError):
    pass


def get_json(url: str, *, token: str | None = None, tries: int = 3):
    headers = {"User-Agent": "profile-impact/1.0 (github profile stats)", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    last: str = ""
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:  # 4xx/5xx
            last = f"HTTP {e.code} for {url}"
        except Exception as e:  # network / JSON
            last = f"{type(e).__name__}: {e} for {url}"
        if attempt < tries:
            import time

            time.sleep(5 * attempt)
    raise FetchError(last)


def num(n: int) -> str:
    return f"{int(n):,}"


def kfmt(n: float) -> str:
    """4,674 -> '4.7k' (what fits on a badge)."""
    return f"{n / 1000:.1f}k".replace(".0k", "k") if n >= 1000 else str(int(n))


# --------------------------------------------------------------------------- npm
def collect_npm() -> tuple[list[dict], int]:
    found = get_json(
        f"https://registry.npmjs.org/-/v1/search?text=maintainer:{NPM_USER}&size=50"
    )
    names = sorted(o["package"]["name"] for o in found.get("objects", []))
    if not names:
        raise FetchError(f"npm returned no packages for {NPM_USER!r} -- refusing to blank the section")

    packages = []
    for name in names:
        meta = get_json(f"https://registry.npmjs.org/{name}")
        month = get_json(f"https://api.npmjs.org/downloads/point/last-month/{name}")
        if month.get("status") == "error":
            raise FetchError(f"npm downloads failed for {name}: {month}")
        packages.append(
            {
                "name": name,
                "version": meta["dist-tags"]["latest"],
                "downloads_month": int(month.get("downloads", 0)),
                "url": f"https://www.npmjs.com/package/{name}",
            }
        )
    packages.sort(key=lambda p: -p["downloads_month"])
    return packages, sum(p["downloads_month"] for p in packages)


# ------------------------------------------------------------------- huggingface
def collect_huggingface() -> dict:
    out = {}
    for kind in ("models", "datasets"):
        listing = get_json(f"https://huggingface.co/api/{kind}?author={HF_USER}&limit=200&full=true")
        rows = []
        for item in listing:
            rid = item["id"].split("/", 1)[-1]
            detail = get_json(
                f"https://huggingface.co/api/{kind}/{urllib.parse.quote(HF_USER, safe='')}/"
                f"{urllib.parse.quote(rid, safe='')}?expand[]=downloadsAllTime&expand[]=likes"
            )
            rows.append(
                {
                    "id": rid,
                    "downloads": int(detail.get("downloadsAllTime", item.get("downloadsAllTime", 0) or 0)),
                    "likes": int(detail.get("likes", 0) or 0),
                }
            )
        if not rows:
            raise FetchError(f"Hugging Face returned no {kind} for {HF_USER!r}")
        rows.sort(key=lambda r: -r["downloads"])
        out[kind] = rows
    return out


# ----------------------------------------------------------------------- github
def collect_github(token: str | None) -> dict:
    repos = get_json(
        f"https://api.github.com/users/{GH_LOGIN}/repos?per_page=100&type=public&sort=pushed", token=token
    )
    if not isinstance(repos, list) or not repos:
        raise FetchError("GitHub returned no repositories")
    user = get_json(f"https://api.github.com/users/{GH_LOGIN}", token=token)
    return {
        "repos": int(user.get("public_repos", len(repos))),
        "stars": sum(int(r.get("stargazers_count", 0)) for r in repos),
    }


# ---------------------------------------------------------------------- render
def render(packages: list[dict], npm_total: int, hf: dict, gh: dict, today: str) -> str:
    hf_models = sum(r["downloads"] for r in hf["models"])
    hf_datasets = sum(r["downloads"] for r in hf["datasets"])
    hf_total = hf_models + hf_datasets

    npm_bits = " &middot; ".join(
        f'[{p["name"]}]({p["url"]}) **{num(p["downloads_month"])}/mo**' for p in packages
    )
    hf_bits = " &middot; ".join(
        [
            f'**{len(hf["models"])} models** {num(hf_models)}',
            f'**{len(hf["datasets"])} datasets** {num(hf_datasets)}',
        ]
    )

    return "\n".join(
        [
            MARK_START,
            "<!-- Regenerated daily by .github/workflows/refresh-impact.yml (scripts/gen-impact.py). -->",
            "<p align=\"center\">",
            f'  <img alt="npm downloads" src="https://img.shields.io/badge/npm-{kfmt(npm_total)}%20downloads%2Fmonth-brightgreen?style=flat-square&logo=npm&logoColor=white" />&nbsp;',
            f'  <img alt="Hugging Face downloads" src="https://img.shields.io/badge/Hugging%20Face-{kfmt(hf_total)}%20downloads-FFD21E?style=flat-square&logo=huggingface&logoColor=black" />&nbsp;',
            f'  <img alt="repositories" src="https://img.shields.io/badge/{gh["repos"]}%20repos-{gh["stars"]}%20stars-181717?style=flat-square&logo=github&logoColor=white" />',
            "</p>",
            "",
            f"**npm** (creator &amp; maintainer) &mdash; {npm_bits}",
            "",
            f"**Hugging Face** [{HF_USER}](https://huggingface.co/{HF_USER}) &mdash; {hf_bits} downloads",
            "",
            f"<sub>Figures pulled from the npm and Hugging Face APIs on {today}.</sub>",
            MARK_END,
        ]
    )


def main() -> None:
    dry = "--dry-run" in sys.argv
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    today = dt.date.today().isoformat()

    print(f"npm:  {NPM_USER}")
    packages, npm_total = collect_npm()
    print(f"hf:   {HF_USER}")
    hf = collect_huggingface()
    print(f"gh:   {GH_LOGIN}")
    gh = collect_github(token)

    block = render(packages, npm_total, hf, gh, today)
    if dry:
        print(block)
        return

    text = README.read_text()
    if MARK_START not in text or MARK_END not in text:
        sys.exit(f"markers {MARK_START} / {MARK_END} not found in README.md")
    new = re.sub(
        re.escape(MARK_START) + r".*?" + re.escape(MARK_END),
        lambda _: block,
        text,
        flags=re.S,
    )
    if new == text:
        print("README.md already up to date")
        return
    README.write_text(new)
    print("updated README.md")


if __name__ == "__main__":
    main()
