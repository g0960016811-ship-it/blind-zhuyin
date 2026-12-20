"""Download and compile OpenVanilla McBopomofo (MIT) lexicon into data/lexicon.tsv.gz."""

from __future__ import annotations

import gzip
import math
import os
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.layout import bpmf_to_keys, normalize_bpmf

DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"

BASE_URL = "https://raw.githubusercontent.com/openvanilla/McBopomofo/master/Source/Data"
FILES = {
    "BPMFBase.txt": f"{BASE_URL}/BPMFBase.txt",
    "BPMFMappings.txt": f"{BASE_URL}/BPMFMappings.txt",
    "phrase.occ": f"{BASE_URL}/phrase.occ",
}
LICENSE_URLS = [
    "https://raw.githubusercontent.com/openvanilla/McBopomofo/master/LICENSE.txt",
    "https://raw.githubusercontent.com/openvanilla/McBopomofo/master/LICENSE",
    "https://raw.githubusercontent.com/openvanilla/McBopomofo/master/LICENSE.md",
]

# Limit phrases stored per exact reading to keep memory and decode speed sharp
MAX_PER_READING_SINGLE = 80
MAX_PER_READING_MULTI = 12


def download_file(url: str, dest: Path, force: bool = False) -> None:
    if dest.exists() and dest.stat().st_size > 0 and not force:
        print(f"[skip] {dest.name} already exists ({dest.stat().st_size:,} bytes)")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"[download] {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "BlindZhuyin-DictBuilder/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    dest.write_bytes(data)
    print(f"  -> saved {dest} ({len(data):,} bytes)")


def parse_phrase_occ(path: Path) -> Dict[str, int]:
    occ: Dict[str, int] = {}
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            phrase = parts[0]
            try:
                cnt = int(parts[1])
            except ValueError:
                continue
            if cnt > 0:
                occ[phrase] = occ.get(phrase, 0) + cnt
    return occ


def parse_bpmf_base(path: Path) -> Tuple[Dict[Tuple[str, str], str], int]:
    """Parse BPMFBase.txt -> {(normalized_bpmf_syl, char): encoding_tag}."""
    entries: Dict[Tuple[str, str], str] = {}
    skipped = 0
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 2:
                skipped += 1
                continue
            ch, raw_syl = parts[0], parts[1]
            if len(ch) != 1:
                skipped += 1
                continue
            norm = normalize_bpmf(raw_syl)
            if not norm or not bpmf_to_keys(norm):
                skipped += 1
                continue
            enc = parts[4].lower() if len(parts) >= 5 else "utf-8"
            key = (norm, ch)
            if key not in entries or enc == "big5":
                entries[key] = enc
    return entries, skipped


def parse_bpmf_mappings(path: Path) -> Tuple[List[Tuple[str, str]], int]:
    """Parse BPMFMappings.txt -> [(space_sep_normalized_bpmf, phrase)]."""
    results: List[Tuple[str, str]] = []
    skipped = 0
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 2:
                skipped += 1
                continue
            phrase = parts[0]
            # Filter overly long phrases (>6 chars) and single chars (handled by BPMFBase)
            if len(phrase) < 2 or len(phrase) > 6:
                continue
            raw_syls = parts[1:]
            if len(raw_syls) != len(phrase):
                # Some formats concatenate readings with no spaces or use hyphens
                if len(raw_syls) == 1 and "-" in raw_syls[0]:
                    raw_syls = raw_syls[0].split("-")
                else:
                    skipped += 1
                    continue
            norm_syls: List[str] = []
            ok = True
            for s in raw_syls:
                ns = normalize_bpmf(s)
                if not ns or not bpmf_to_keys(ns):
                    ok = False
                    break
                norm_syls.append(ns)
            if not ok:
                skipped += 1
                continue
            results.append((" ".join(norm_syls), phrase))
    return results, skipped


def build_lexicon(force_download: bool = False) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    for name, url in FILES.items():
        download_file(url, RAW_DIR / name, force=force_download)

    lic_dest = DATA_DIR / "LICENSE-McBopomofo.txt"
    if not lic_dest.exists() or force_download:
        for lurl in LICENSE_URLS:
            try:
                download_file(lurl, lic_dest, force=force_download)
                break
            except Exception as exc:
                print(f"[warn] License URL failed ({lurl}): {exc}")

    print("\n[parse] phrase.occ ...")
    occ = parse_phrase_occ(RAW_DIR / "phrase.occ")
    total_occ = sum(occ.values())
    print(f"  {len(occ):,} phrase occurrence entries, total count = {total_occ:,}")

    print("[parse] BPMFBase.txt ...")
    base_entries, base_skipped = parse_bpmf_base(RAW_DIR / "BPMFBase.txt")
    print(f"  {len(base_entries):,} char-reading pairs (skipped {base_skipped:,})")

    print("[parse] BPMFMappings.txt ...")
    mapping_entries, map_skipped = parse_bpmf_mappings(RAW_DIR / "BPMFMappings.txt")
    print(f"  {len(mapping_entries):,} multi-char phrase-reading pairs (skipped {map_skipped:,})")

    # Debug hint if parsing yielded unexpectedly few entries
    if len(base_entries) < 5000 or len(mapping_entries) < 20000:
        print("\n[WARNING] Unexpectedly small parse result! Sample lines:")
        for fn in ("BPMFBase.txt", "BPMFMappings.txt", "phrase.occ"):
            p = RAW_DIR / fn
            print(f"--- {fn} ---")
            with p.open("r", encoding="utf-8") as f:
                for i in range(5):
                    ln = f.readline()
                    if not ln:
                        break
                    print(f"  {i+1}: {ln.rstrip()!r}")
        sys.exit(2)

    # Combine entries and compute log-probabilities
    # Use a smoothed denominator based on corpus total_occ
    denom = float(max(total_occ, 1_000_000))
    by_reading: Dict[str, Dict[str, float]] = defaultdict(dict)
    distinct_syls = set()
    unique_chars = set()
    unique_phrases = set()

    # Single characters
    for (syl, ch), enc in base_entries.items():
        cnt = occ.get(ch, 0)
        if cnt > 0:
            lp = math.log((cnt + 1.0) / denom)
        elif enc == "big5":
            lp = math.log(0.5 / denom)
        else:
            lp = math.log(0.05 / denom) - 2.0
        # Store slightly rounded float
        prev = by_reading[syl].get(ch)
        if prev is None or lp > prev:
            by_reading[syl][ch] = lp
        distinct_syls.add(syl)
        unique_chars.add(ch)

    # Multi-character phrases (give slight structural preference so real words win ties)
    for reading, phrase in mapping_entries:
        cnt = occ.get(phrase, 0)
        if cnt > 0:
            lp = math.log((cnt + 1.0) / denom)
        else:
            # Uncounted phrase from McBopomofo curated list still gets a reasonable baseline
            lp = math.log(0.8 / denom)
        prev = by_reading[reading].get(phrase)
        if prev is None or lp > prev:
            by_reading[reading][phrase] = lp
        for s in reading.split():
            distinct_syls.add(s)
        unique_phrases.add(phrase)

    # Ensure key everyday modern Taiwan phrases exist in lexicon with good weights
    modern_boosts = [
        ("ㄔㄚ ㄐㄧㄢˋ", "插件", 500),
        ("ㄇㄤˊ ㄉㄚˇ", "盲打", 300),
        ("ㄐㄧㄢˋ ㄆㄢˊ", "鍵盤", 2000),
        ("ㄉㄧㄢˋ ㄋㄠˇ", "電腦", 5000),
        ("ㄔㄥˊ ㄕˋ", "程式", 4000),
        ("ㄓㄨˋ ㄧㄣ", "注音", 2000),
        ("ㄉㄚˇ ㄗˋ", "打字", 2500),
        ("ㄖㄨㄥˊ ㄘㄨㄛˋ", "容錯", 300),
        ("ㄍㄠˇ ㄉㄧㄥˋ", "搞定", 800),
        ("ㄅㄨˋ ㄧㄠˋ", "不要", 15000),
        ("ㄕㄨ ㄖㄨˋ ㄈㄚˇ", "輸入法", 1500),
        ("ㄨㄞˋ ㄐㄧㄝ ㄐㄧㄢˋ ㄆㄢˊ", "外接鍵盤", 300),
        ("ㄅㄧㄠ ㄕˋ", "標示", 1500),
        ("ㄇㄟˊ ㄧㄡˇ", "沒有", 30000),
        ("ㄨㄛˇ ㄒㄧㄤˇ ㄧㄠˋ", "我想要", 5000),
        ("ㄍㄞˇ ㄍㄨㄛˋ ㄌㄞˊ", "改過來", 1000),
    ]

    # Comprehensive Taiwanese conversational modal particles (both neutral & tonal variants)
    taiwan_particles = [
        # Single-char modal particles
        ("ㄛ", "喔", 8000), ("ㄛ˙", "喔", 7000), ("ㄛˋ", "喔", 4500), ("ㄛˊ", "喔", 3000),
        ("ㄛ", "哦", 5000), ("ㄛˊ", "哦", 5500), ("ㄛ˙", "哦", 4000), ("ㄛˋ", "哦", 3000),
        ("ㄝ", "欸", 7000), ("ㄝˊ", "欸", 4500), ("ㄝˇ", "欸", 3500), ("ㄝˋ", "欸", 4000),
        ("ㄟ", "欸", 5000), ("ㄟˇ", "欸", 3500), ("ㄟˋ", "欸", 3500),
        ("ㄚ", "啊", 18000), ("ㄚ˙", "啊", 16000), ("ㄚˊ", "啊", 5000), ("ㄚˋ", "啊", 4500),
        ("ㄌㄚ", "啦", 12000), ("ㄌㄚ˙", "啦", 14000),
        ("ㄇㄚ", "嘛", 9000), ("ㄇㄚ˙", "嘛", 11000),
        ("ㄧㄝ", "耶", 6500), ("ㄧㄝ˙", "耶", 6000), ("ㄧㄝˊ", "耶", 3500), ("ㄧㄝˋ", "耶", 3000),
        ("ㄅㄚ", "吧", 14000), ("ㄅㄚ˙", "吧", 16000),
        ("ㄋㄧㄝ", "捏", 4500), ("ㄋㄧㄝ˙", "捏", 4000),
        ("ㄏㄡ", "齁", 4500), ("ㄏㄡ˙", "齁", 4000), ("ㄏㄡˋ", "齁", 3000),
        ("ㄋㄚ˙", "吶", 3000), ("ㄋㄚ", "吶", 2500), ("ㄋㄚˋ", "吶", 2500),
        ("ㄧㄚ", "呀", 9000), ("ㄧㄚ˙", "呀", 8500),
        ("ㄋㄜ˙", "呢", 15000), ("ㄋㄜ", "呢", 10000),
        ("ㄇㄚ˙", "嗎", 18000), ("ㄇㄚ", "嗎", 14000),
        ("ㄏㄚˊ", "蛤", 4500), ("ㄏㄚˇ", "蛤", 3000), ("ㄏㄚ", "蛤", 2500),
        ("ㄨㄚ", "哇", 6000), ("ㄨㄚ˙", "哇", 4500),
        ("ㄏㄟ", "嘿", 4500), ("ㄏㄟˋ", "嘿", 3500),
        ("ㄛ", "噢", 2500), ("ㄛˋ", "噢", 2500),
        ("ㄞ", "唉", 5500), ("ㄞˋ", "唉", 4000),
        ("ㄆㄨ", "噗", 2500), ("ㄏㄚ", "哈", 8000),
        ("ㄣ", "嗯", 9000), ("ㄣˋ", "嗯", 5000),
        ("ㄏㄥ", "哼", 3500), ("ㄏㄥˋ", "哼", 3500),
        # Common Taiwan 2-4 char conversational particle phrases
        ("ㄏㄠˇ ㄛ", "好喔", 3500), ("ㄏㄠˇ ㄛ˙", "好喔", 3500),
        ("ㄕˋ ㄛ", "是喔", 3500), ("ㄕˋ ㄛ˙", "是喔", 3500),
        ("ㄉㄨㄟˋ ㄛ", "對喔", 3200), ("ㄉㄨㄟˋ ㄛ˙", "對喔", 3200),
        ("ㄓㄜˋ ㄧㄤˋ ㄛ", "這樣喔", 2600), ("ㄓㄜˋ ㄧㄤˋ ㄛ˙", "這樣喔", 2600),
        ("ㄓㄣ ㄉㄜ˙ ㄛ", "真的喔", 2400), ("ㄓㄣ ㄉㄜ˙ ㄛ˙", "真的喔", 2400),
        ("ㄌㄧㄠˇ ㄐㄧㄝˇ ㄛ", "了解喔", 2200), ("ㄌㄧㄠˇ ㄐㄧㄝˇ ㄛ˙", "了解喔", 2200),
        ("ㄎㄜˇ ㄧˇ ㄛ", "可以喔", 2600), ("ㄎㄜˇ ㄧˇ ㄛ˙", "可以喔", 2600),
        ("ㄒㄧㄝˋ ㄒㄧㄝˋ ㄛ", "謝謝喔", 2600), ("ㄒㄧㄝˋ ㄒㄧㄝˋ ㄛ˙", "謝謝喔", 2600),
        ("ㄉㄨㄟˋ ㄚ", "對啊", 5000), ("ㄉㄨㄟˋ ㄚ˙", "對啊", 5000),
        ("ㄏㄠˇ ㄚ", "好啊", 5000), ("ㄏㄠˇ ㄚ˙", "好啊", 5000),
        ("ㄕˋ ㄚ", "是啊", 4500), ("ㄕˋ ㄚ˙", "是啊", 4500),
        ("ㄓㄣ ㄉㄜ˙ ㄚ", "真的啊", 2800), ("ㄓㄣ ㄉㄜ˙ ㄚ˙", "真的啊", 2800),
        ("ㄉㄨㄟˋ ㄧㄚ", "對呀", 3200), ("ㄉㄨㄟˋ ㄧㄚ˙", "對呀", 3200),
        ("ㄏㄠˇ ㄧㄚ", "好呀", 3200), ("ㄏㄠˇ ㄧㄚ˙", "好呀", 3200),
        ("ㄕˋ ㄧㄚ", "是呀", 3000), ("ㄕˋ ㄧㄚ˙", "是呀", 3000),
        ("ㄏㄠˇ ㄌㄚ", "好啦", 4500), ("ㄏㄠˇ ㄌㄚ˙", "好啦", 4500),
        ("ㄉㄨㄟˋ ㄌㄚ", "對啦", 4000), ("ㄉㄨㄟˋ ㄌㄚ˙", "對啦", 4000),
        ("ㄗㄡˇ ㄌㄚ", "走啦", 3000), ("ㄗㄡˇ ㄌㄚ˙", "走啦", 3000),
        ("ㄙㄨㄢˋ ㄌㄚ", "算啦", 3000), ("ㄙㄨㄢˋ ㄌㄚ˙", "算啦", 3000),
        ("ㄇㄟˊ ㄕˋ ㄌㄚ", "沒事啦", 2800), ("ㄇㄟˊ ㄕˋ ㄌㄚ˙", "沒事啦", 2800),
        ("ㄅㄨˋ ㄩㄥˋ ㄌㄚ", "不用啦", 2800), ("ㄅㄨˋ ㄩㄥˋ ㄌㄚ˙", "不用啦", 2800),
        ("ㄅㄨˋ ㄧㄠˋ ㄌㄚ", "不要啦", 2800), ("ㄅㄨˋ ㄧㄠˋ ㄌㄚ˙", "不要啦", 2800),
        ("ㄅㄞˋ ㄊㄨㄛ ㄌㄚ", "拜託啦", 2400), ("ㄅㄞˋ ㄊㄨㄛ ㄌㄚ˙", "拜託啦", 2400),
        ("ㄏㄠˇ ㄅㄚ", "好吧", 4500), ("ㄏㄠˇ ㄅㄚ˙", "好吧", 4500),
        ("ㄉㄨㄟˋ ㄅㄚ", "對吧", 4500), ("ㄉㄨㄟˋ ㄅㄚ˙", "對吧", 4500),
        ("ㄕˋ ㄅㄚ", "是吧", 4000), ("ㄕˋ ㄅㄚ˙", "是吧", 4000),
        ("ㄗㄡˇ ㄅㄚ", "走吧", 3200), ("ㄗㄡˇ ㄅㄚ˙", "走吧", 3200),
        ("ㄌㄞˊ ㄅㄚ", "來吧", 3200), ("ㄌㄞˊ ㄅㄚ˙", "來吧", 3200),
        ("ㄙㄨㄢˋ ㄌㄜ˙ ㄅㄚ", "算了吧", 3000), ("ㄙㄨㄢˋ ㄌㄜ˙ ㄅㄚ˙", "算了吧", 3000),
        ("ㄉㄨㄟˋ ㄇㄚ", "對嘛", 3200), ("ㄉㄨㄟˋ ㄇㄚ˙", "對嘛", 3200),
        ("ㄐㄧㄡˋ ㄕˋ ㄇㄚ", "就是嘛", 2800), ("ㄐㄧㄡˋ ㄕˋ ㄇㄚ˙", "就是嘛", 2800),
        ("ㄍㄢˋ ㄇㄚ", "幹嘛", 4000), ("ㄍㄢˋ ㄇㄚ˙", "幹嘛", 4000),
        ("ㄏㄠˇ ㄇㄚ", "好嘛", 3000), ("ㄏㄠˇ ㄇㄚ˙", "好嘛", 3000),
        ("ㄏㄠˇ ㄧㄝ", "好耶", 3000), ("ㄏㄠˇ ㄧㄝ˙", "好耶", 3000),
        ("ㄉㄨㄟˋ ㄧㄝ", "對耶", 3000), ("ㄉㄨㄟˋ ㄧㄝ˙", "對耶", 3000),
        ("ㄓㄣ ㄉㄜ˙ ㄧㄝ", "真的耶", 2600), ("ㄓㄣ ㄉㄜ˙ ㄧㄝ˙", "真的耶", 2600),
        ("ㄝ ㄝ", "欸欸", 2400), ("ㄟ ㄟ", "欸欸", 2400),
        ("ㄉㄨㄟˋ ㄋㄧㄝ", "對捏", 2400), ("ㄏㄠˇ ㄋㄧㄝ", "好捏", 2400), ("ㄓㄣ ㄉㄜ˙ ㄋㄧㄝ", "真的捏", 2200),
        ("ㄉㄨㄟˋ ㄏㄡ", "對齁", 2600), ("ㄏㄠˇ ㄏㄡ", "好齁", 2400), ("ㄕˋ ㄏㄡ", "是齁", 2400),
        ("ㄓㄜˋ ㄧㄤˋ ㄏㄡ", "這樣齁", 2200),
        ("ㄏㄚ ㄏㄚ", "哈哈", 7000), ("ㄏㄚ ㄏㄚ ㄏㄚ", "哈哈哈", 5000),
        ("ㄒㄧㄠˋ ㄙˇ", "笑死", 3000), ("ㄓㄣ ㄉㄜ˙ ㄐㄧㄚˇ ㄉㄜ˙", "真的假的", 3500),
        ("ㄇㄟˊ ㄔㄚ", "沒差", 3200), ("ㄇㄟˊ ㄕˋ", "沒事", 5000), ("ㄏㄞˊ ㄏㄠˇ", "還好", 5000),
        ("ㄉㄨㄟˋ ㄌㄜ˙", "對了", 5000), ("ㄗㄣˇ ㄇㄜ˙ ㄌㄜ˙", "怎麼了", 4500),
        ("ㄙㄨㄢˋ ㄌㄜ˙", "算了", 5000), ("ㄏㄠˇ ㄌㄜ˙", "好了", 6000), ("ㄉㄨㄥˇ ㄌㄜ˙", "懂了", 3500),
    ]
    modern_boosts.extend(taiwan_particles)
    for raw_r, ph, min_cnt in modern_boosts:
        ns = " ".join(normalize_bpmf(s) for s in raw_r.split())
        if all(bpmf_to_keys(s) for s in ns.split()):
            lp = math.log((max(occ.get(ph, 0), min_cnt) + 1.0) / denom)
            prev = by_reading[ns].get(ph)
            if prev is None or lp > prev:
                by_reading[ns][ph] = lp
            unique_phrases.add(ph)
            for s in ns.split():
                distinct_syls.add(s)

    # Write compact sorted TSV.gz
    out_path = DATA_DIR / "lexicon.tsv.gz"
    total_written = 0
    single_written = 0
    multi_written = 0

    with gzip.open(out_path, "wt", encoding="utf-8", compresslevel=6) as out:
        for reading in sorted(by_reading.keys()):
            items = sorted(by_reading[reading].items(), key=lambda x: x[1], reverse=True)
            is_single = " " not in reading
            cap = MAX_PER_READING_SINGLE if is_single else MAX_PER_READING_MULTI
            for phrase, lp in items[:cap]:
                out.write(f"{reading}\t{phrase}\t{lp:.4f}\n")
                total_written += 1
                if is_single:
                    single_written += 1
                else:
                    multi_written += 1

    size_kb = out_path.stat().st_size / 1024.0
    print("\n[done] Compiled lexicon:")
    print(f"  Output: {out_path} ({size_kb:.1f} KB)")
    print(f"  Distinct syllables: {len(distinct_syls):,}")
    print(f"  Unique single chars: {len(unique_chars):,}")
    print(f"  Unique multi-char phrases: {len(unique_phrases):,}")
    print(f"  Rows written: {total_written:,} (single: {single_written:,}, multi: {multi_written:,})")

    # Build character-bigram conditional log-probability table for LocalTypingAI
    print("\n[build] data/bigrams.tsv.gz ...")
    bigram_counts: Dict[Tuple[str, str], int] = defaultdict(int)
    left_totals: Dict[str, int] = defaultdict(int)
    seen_phrases = set()
    for _reading, phrase in mapping_entries:
        if phrase in seen_phrases or len(phrase) < 2:
            continue
        seen_phrases.add(phrase)
        cnt = max(1, occ.get(phrase, 1))
        for i in range(len(phrase) - 1):
            c1, c2 = phrase[i], phrase[i + 1]
            bigram_counts[(c1, c2)] += cnt
            left_totals[c1] += cnt

    # Add everyday modern pair counts to strengthen common Taiwan transitions
    for _raw_r, phrase, min_cnt in modern_boosts:
        if len(phrase) < 2:
            continue
        for i in range(len(phrase) - 1):
            c1, c2 = phrase[i], phrase[i + 1]
            if bigram_counts[(c1, c2)] < min_cnt:
                diff = min_cnt - bigram_counts[(c1, c2)]
                bigram_counts[(c1, c2)] = min_cnt
                left_totals[c1] += diff

    scored_bigrams: List[Tuple[str, str, float, int]] = []
    for (c1, c2), cnt in bigram_counts.items():
        lp = math.log((cnt + 0.5) / (left_totals[c1] + 50.0))
        scored_bigrams.append((c1, c2, lp, cnt))

    # Keep top 120,000 most informative bigrams by occurrence count
    scored_bigrams.sort(key=lambda x: (x[3], x[2]), reverse=True)
    kept = scored_bigrams[:120_000]
    kept.sort(key=lambda x: (x[0], x[1]))

    bg_path = DATA_DIR / "bigrams.tsv.gz"
    with gzip.open(bg_path, "wt", encoding="utf-8", compresslevel=6) as out:
        for c1, c2, lp, _cnt in kept:
            out.write(f"{c1}\t{c2}\t{lp:.4f}\n")

    bg_kb = bg_path.stat().st_size / 1024.0
    print(f"  Output: {bg_path} ({bg_kb:.1f} KB)")
    print(f"  Total unique bigrams seen: {len(scored_bigrams):,}, written: {len(kept):,}")


if __name__ == "__main__":
    force = "--force" in sys.argv
    build_lexicon(force_download=force)
