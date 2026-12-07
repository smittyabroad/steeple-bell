#!/usr/bin/env python3
"""Fetch strictly verified Public Domain and CC0 sacred/hymn MIDIs from Mutopia Project."""

from __future__ import annotations

import csv
import hashlib
import html
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.audio.synth import parse_midi_notes  # noqa: E402

BASE_TABLE_URL = "https://www.mutopiaproject.org/cgibin/make-table.cgi"

BACH_SACRED_KEYWORDS = (
    "chorale", "choral", "orgelbüchlein", "orgelbuchlein", "schübler", "schubler",
    "wachet auf", "nun komm", "in dulci jubilo", "vom himmel hoch", "puer natus",
    "gelobet seist du", "christum wir sollen loben", "gottes sohn ist kommen",
    "herr christ, der ein", "lob sei dem allmächtigen", "der tag, der ist so freudenreich",
    "christ lag", "jesus christus, unser heiland", "christ ist erstanden",
    "erschienen ist", "heut triumphieret", "komm, gott schöpfer", "komm, heiliger geist",
    "o mensch, bewein", "o lamm gottes", "christe, du lamm gottes", "da jesus an dem kreuze",
    "herzliebster jesu", "o haupt voll blut", "aus tiefer not", "durch adams fall",
    "ich ruf zu dir", "jesu, meine freude", "wer nur den lieben gott", "ein feste burg",
    "vater unser", "allein gott in der höh", "wir glauben all", "valet will ich",
    "schmücke dich", "nun freut euch", "nun danket", "lobet den herren",
    "jesu, joy", "bwv 147", "bwv 140", "bwv 599", "bwv 600", "bwv 601", "bwv 602",
    "bwv 603", "bwv 604", "bwv 605", "bwv 606", "bwv 607", "bwv 608", "bwv 609",
    "bwv 610", "bwv 611", "bwv 612", "bwv 613", "bwv 614", "bwv 615", "bwv 616",
    "bwv 617", "bwv 618", "bwv 619", "bwv 620", "bwv 621", "bwv 622", "bwv 623",
    "bwv 624", "bwv 625", "bwv 626", "bwv 627", "bwv 628", "bwv 629", "bwv 630",
    "bwv 631", "bwv 632", "bwv 633", "bwv 634", "bwv 635", "bwv 636", "bwv 637",
    "bwv 638", "bwv 639", "bwv 640", "bwv 641", "bwv 642", "bwv 643", "bwv 644",
    "bwv 645", "bwv 646", "bwv 647", "bwv 648", "bwv 649", "bwv 650",
    "bwv 651", "bwv 652", "bwv 653", "bwv 654", "bwv 655", "bwv 656", "bwv 657",
    "bwv 658", "bwv 659", "bwv 660", "bwv 661", "bwv 662", "bwv 663", "bwv 664",
    "bwv 665", "bwv 666", "bwv 667", "bwv 668",
)


def classify_seasonal(title: str, composer: str) -> str:
    low = f"{title} {composer}".lower()
    if any(k in low for k in (
        "advent", "wachet auf", "nun komm", "gottes sohn ist kommen", "emmanuel", "comfort", "sleepers",
        "winchester new", "stuttgart", "ermuntre dich",
        "bwv 599", "bwv 600", "bwv 601", "bwv 602", "bwv 645",
    )):
        return "Advent"
    if any(k in low for k in (
        "minuit", "o holy night", "christmas", "noel", "noël", "nativity", "bethlehem", "silent night",
        "stille nacht", "es ist ein' ros", "es ist ein ros", "in dulci jubilo", "vom himmel hoch", "von himmel hoch",
        "puer natus", "gelobet seist du", "christum wir sollen", "der tag, der ist so freudenreich",
        "adeste", "joy to the world", "hark", "manger", "away in a manger", "first nowell", "first noel",
        "antioch", "carol (", "cranham", "greensleeves", "irby", "mendelssohn (hymntune)", "mueller",
        "regent square", "st. louis", "all my heart this night rejoices",
        "bwv 603", "bwv 604", "bwv 605", "bwv 606", "bwv 607", "bwv 608", "bwv 609", "bwv 610", "bwv 611", "bwv 612",
    )):
        return "Christmas"
    if any(k in low for k in (
        "epiphany", "three kings", "herr christ, der ein", "wie schön leuchtet", "wie schon leuchtet",
        "wie schoen leuchtet", "brightest and best", "mit fried und freud", "dix (",
        "bwv 613", "bwv 614", "bwv 615", "bwv 616",
    )):
        return "Epiphany"
    if any(k in low for k in (
        "lent", "passion", "cross", "calvary", "o mensch, bewein", "o lamm gottes", "christe, du lamm",
        "da jesus an dem kreuze", "herzliebster jesu", "o haupt voll blut", "aus tiefer not", "ich ruf zu dir",
        "sacred head", "forty days", "stabat mater", "miserere", "alas! and did my savior bleed",
        "st. theodulph", "valet will ich dir geben",
        "bwv 618", "bwv 619", "bwv 620", "bwv 621", "bwv 622", "bwv 623", "bwv 624",
    )):
        return "Lent"
    if any(k in low for k in (
        "easter", "resurrection", "christ lag", "erschienen ist", "heut triumphieret", "christ ist erstanden",
        "jesus meine zuversicht", "jesus, meine zuversicht", "jesus christus, unser heiland, der den tod",
        "o filii", "surrexit", "alleluia", "diademata", "ellacombe", "llanfair", "mit freuden zart",
        "bwv 625", "bwv 626", "bwv 627", "bwv 628", "bwv 629", "bwv 630",
    )):
        return "Easter"
    if any(k in low for k in (
        "pentecost", "heiliger geist", "holy spirit", "holy ghost", "komm, gott schöpfer", "komm, gott schopfer",
        "komm, heiliger geist", "veni creator", "veni sancte", "whitsun", "the spirit of god", "nicaea",
        "bwv 631", "bwv 651", "bwv 652", "bwv 667",
    )):
        return "Pentecost"
    return "Ordinary Time"


def _strip_tags(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def _has_post_1930_year(text: str) -> bool:
    for m in re.finditer(r"\b(19\d{2}|20\d{2})\b", text):
        yr = int(m.group(1))
        if yr >= 1931:
            return True
    return False


def fetch_table_page(params: dict[str, str]) -> str:
    url = BASE_TABLE_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "SteepleBell-AssetFetcher/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse_pieces_from_html(page_html: str) -> list[dict[str, str]]:
    # Each piece is rendered inside <table class="table-bordered result-table">
    blocks = page_html.split('<table class="table-bordered result-table">')[1:]
    results: list[dict[str, str]] = []
    for blk in blocks:
        blk = blk.split("</table>", 1)[0]
        tds = re.findall(r"<td[^>]*>(.*?)</td>", blk, flags=re.S)
        if len(tds) < 12:
            continue
        title = _strip_tags(tds[0])
        composer = _strip_tags(tds[1]).removeprefix("by ").strip()
        instr = _strip_tags(tds[4])
        year_str = _strip_tags(tds[5])
        style = _strip_tags(tds[6])
        edition = _strip_tags(tds[8])
        lic_html = tds[9]
        lic_text = _strip_tags(lic_html)
        info_m = re.search(r"piece-info\.cgi\?id=(\d+)", tds[10])
        piece_id = info_m.group(1) if info_m else ""
        mid_m = re.search(r'href="(https://www\.mutopiaproject\.org/ftp/[^"]+\.mid)"', blk)
        if not mid_m:
            continue
        mid_url = mid_m.group(1)

        # Strict license verification
        is_pd = "legal.html#publicdomain" in lic_html or lic_text == "Public Domain"
        is_cc0 = "creativecommons.org/publicdomain/zero" in lic_html or "Creative Commons Zero" in lic_text
        if not (is_pd or is_cc0):
            continue

        # Zero-doubt year check on edition/composer/composition year
        if _has_post_1930_year(edition) or _has_post_1930_year(year_str):
            continue

        results.append({
            "piece_id": piece_id,
            "title": title,
            "composer": composer,
            "instrument": instr,
            "year": year_str,
            "style": style,
            "edition": edition,
            "license": "CC0 1.0" if is_cc0 else "Public Domain",
            "mid_url": mid_url,
        })
    return results


def fetch_all_matching(base_params: dict[str, str], max_pages: int = 40) -> list[dict[str, str]]:
    seen_ids: set[str] = set()
    all_items: list[dict[str, str]] = []
    for page in range(max_pages):
        params = dict(base_params)
        if page > 0:
            params["startat"] = str(page * 10)
        page_html = fetch_table_page(params)
        items = parse_pieces_from_html(page_html)
        if not items and "piece-info.cgi" not in page_html:
            break
        for it in items:
            key = it["piece_id"] or it["mid_url"]
            if key not in seen_ids:
                seen_ids.add(key)
                all_items.append(it)
        if f"startat={(page + 1) * 10}" not in page_html:
            break
    return all_items


def sanitize_filename(piece_id: str, title: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", title).strip("_")[:55]
    return f"mutopia_{piece_id}_{slug}.mid"


def main() -> None:
    root = Path(__file__).resolve().parent.parent.parent
    out_dir = root / "public_domain_pack" / "Mutopia_PD_Collection"
    out_dir.mkdir(parents=True, exist_ok=True)

    candidates: dict[str, dict[str, str]] = {}

    # 1. All Public Domain & CC0 Hymns
    for lic in ("Public Domain", "Creative Commons Zero"):
        items = fetch_all_matching({"Style": "Hymn", "License": lic, "Filter": "Filter"})
        print(f"Mutopia Style=Hymn ({lic}): {len(items)} zero-doubt pieces")
        for it in items:
            candidates[it["mid_url"]] = it

    # 2. J.S. Bach sacred chorales & organ preludes (PD & CC0)
    for lic in ("Public Domain", "Creative Commons Zero"):
        bach_items = fetch_all_matching({"Composer": "BachJS", "License": lic, "Filter": "Filter"}, max_pages=60)
        kept_bach = 0
        for it in bach_items:
            low = it["title"].lower()
            if any(k in low for k in BACH_SACRED_KEYWORDS):
                candidates[it["mid_url"]] = it
                kept_bach += 1
        print(f"Mutopia BachJS sacred ({lic}): {kept_bach} pieces (of {len(bach_items)} scanned)")

    # Download and validate MIDIs
    catalog_rows: list[dict[str, str]] = []
    seen_titles: set[str] = set()
    for mid_url, it in sorted(candidates.items(), key=lambda kv: (kv[1]["style"], kv[1]["title"])):
        title_key = re.sub(r"\s+", " ", it["title"].lower()).strip()
        if title_key in seen_titles:
            continue
        fname = sanitize_filename(it["piece_id"] or "0", it["title"])
        dst = out_dir / fname
        if not dst.exists():
            req = urllib.request.Request(mid_url, headers={"User-Agent": "SteepleBell-AssetFetcher/1.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
            if not raw.startswith(b"MThd"):
                continue
            dst.write_bytes(raw)
        try:
            events, dur = parse_midi_notes(dst)
        except Exception:
            dst.unlink(missing_ok=True)
            continue
        if len(events) < 8 or dur < 5.0:
            dst.unlink(missing_ok=True)
            continue

        seen_titles.add(title_key)
        season = classify_seasonal(it["title"], it["composer"])
        sha = hashlib.sha256(dst.read_bytes()).hexdigest()
        catalog_rows.append({
            "filename": fname,
            "title": it["title"],
            "composer": it["composer"],
            "piece_id": it["piece_id"],
            "source_url": mid_url,
            "edition": it["edition"],
            "license": it["license"],
            "season": season,
            "duration_sec": f"{dur:.2f}",
            "sha256": sha,
        })

    with (out_dir / "MUTOPIA-CATALOG.csv").open("w", newline="", encoding="utf-8") as cf:
        writer = csv.DictWriter(
            cf,
            fieldnames=["filename", "title", "composer", "piece_id", "source_url", "edition", "license", "season", "duration_sec", "sha256"],
        )
        writer.writeheader()
        writer.writerows(catalog_rows)

    print(f"Saved {len(catalog_rows)} verified Mutopia PD/CC0 MIDIs to {out_dir}")


if __name__ == "__main__":
    main()
