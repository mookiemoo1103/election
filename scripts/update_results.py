#!/usr/bin/env python3
"""Refresh publicly visible DDHQ election results into results.json.

This reads public race pages only; it does not access or circumvent the
Louisiana SOS media-only API.
"""
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results.json"
PAGES = {
    "sheriff": "https://votes.decisiondeskhq.com/races/2026-12-12/louisiana-st-tammany-parish-sheriff-runoff",
    "city_court": "https://votes.decisiondeskhq.com/races/2026-12-12/louisiana-east-st-tammany-city-court-judge-runoff",
    "proposition": "https://votes.decisiondeskhq.com/races/2026-12-12/louisiana-st-tammany-parish-proposition-025-su-tax-nonpartisan-ballot-question",
}
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; StTammanyElectionResults/1.0; +https://github.com/mookiemoo1103/election)"}

def clean_number(value):
    value = value.replace(",", "").strip()
    match = re.search(r"-?\d+(?:\.\d+)?", value)
    return float(match.group()) if match else None

def parse_page(url):
    response = requests.get(url, headers=HEADERS, timeout=25)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    rows = []
    for tr in soup.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
        if cells:
            rows.append(cells)

    # DDHQ may render accessible div-based rows instead of native table rows.
    if not rows:
        for row in soup.select('[role="row"]'):
            cells = [c.get_text(" ", strip=True) for c in row.select('[role="cell"],[role="columnheader"]')]
            if cells:
                rows.append(cells)

    header_index = None
    indexes = None
    for n, row in enumerate(rows):
        low = [x.lower() for x in row]
        if any("candidate" in x for x in low) and any("vote" in x for x in low):
            header_index = n
            indexes = {
                "candidate": next(i for i, x in enumerate(low) if "candidate" in x),
                "votes": next(i for i, x in enumerate(low) if "vote" in x),
                "pct": next((i for i, x in enumerate(low) if "pct" in x or "%" in x), None),
            }
            break

    results = []
    if header_index is not None:
        for row in rows[header_index + 1:]:
            if len(row) <= max(indexes["candidate"], indexes["votes"]):
                continue
            name = row[indexes["candidate"]].strip()
            votes = clean_number(row[indexes["votes"]])
            pct = clean_number(row[indexes["pct"]]) if indexes["pct"] is not None and len(row) > indexes["pct"] else None
            if name and votes is not None:
                results.append({"candidate": name, "votes": int(votes), "pct": pct})
    if not results:
        # Fail closed: never guess values or overwrite a prior good snapshot.
        raise ValueError("Could not identify the public candidate/vote table")
    return results

def main():
    prior = {}
    if OUT.exists():
        try:
            prior = json.loads(OUT.read_text())
        except Exception:
            prior = {}

    snapshot = {
        "source": "Decision Desk HQ public race pages",
        "source_url": "https://votes.decisiondeskhq.com/elections/2026-12-12/louisiana/st-tammany",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "races": prior.get("races", {}),
        "refresh": {},
    }
    for race, url in PAGES.items():
        try:
            candidates = parse_page(url)
            snapshot["races"][race] = {"url": url, "candidates": candidates}
            snapshot["refresh"][race] = "ok"
        except Exception as exc:
            snapshot["refresh"][race] = f"unavailable: {type(exc).__name__}"
            if race not in snapshot["races"]:
                snapshot["races"][race] = {"url": url, "candidates": []}

    payload = json.dumps(snapshot, indent=2) + "\n"
    OUT.write_text(payload)
    print(json.dumps({"refresh": snapshot["refresh"], "races": {k: v.get("candidates", []) for k, v in snapshot["races"].items()}}, indent=2))
    subprocess.run(["git", "config", "user.name", "github-actions[bot]"], cwd=ROOT, check=True)
    subprocess.run(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"], cwd=ROOT, check=True)
    # The site owner may commit while this scheduled scrape is running.
    # Rebase safely by resetting to the latest main, then re-applying only our JSON snapshot.
    subprocess.run(["git", "fetch", "origin", "main"], cwd=ROOT, check=True)
    subprocess.run(["git", "reset", "--hard", "origin/main"], cwd=ROOT, check=True)
    OUT.write_text(payload)
    subprocess.run(["git", "add", "results.json"], cwd=ROOT, check=True)
    changed = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode != 0
    if changed:
        subprocess.run(["git", "commit", "-m", "Refresh public election results"], cwd=ROOT, check=True)
        subprocess.run(["git", "push"], cwd=ROOT, check=True)

if __name__ == "__main__":
    main()
