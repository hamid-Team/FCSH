#!/usr/bin/env python3
"""Resolve and download the curated hardware plates used in the thesis.

The list is fixed by hand (CURATED) so the figure set cannot drift when the
Commons search index changes. Every entry must be a freely redistributable
photograph of the part the thesis actually uses, or of its nearest published
equivalent, in which case the caption in the thesis says "equivalent part".
Modules that no free photograph covers are listed in NO_PHOTO and drawn as
TikZ schematics in the thesis instead -- a stock photo of a different part is
never substituted silently.

Licences accepted: CC0, Public Domain, CC BY, CC BY-SA (any version).
Attribution for every file is written to figures/hardware/credits.json.
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

UA = "thesis-build/1.0 (academic research; mailto:research@example.edu)"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, "..", "figures", "hardware"))
META = os.path.join(OUT, "credits.json")

GOOD = re.compile(r"^(cc0|pd|pdm|public domain|cc by|cc by-sa)", re.I)

# key -> (search string, words that must appear in the file title)
CURATED = {
    "pico2":     ("Raspberry PI Pico 2", ["pico 2"]),
    "pizero2w":  ("Raspberry PI Zero 2 W TOP", ["zero 2"]),
    "pixhawk":   ("Pixhawk", ["pixhawk"]),
    "mpu6050":   ("GY-521 MPU-6050 Module", ["mpu"]),
    "bmp280":    ("BMP280", ["bmp280"]),
    "ina219":    ("INA219 high side", ["ina219"]),
    "gps_ublox": ("GPS ublox NEO-M6", ["neo"]),
    "tfmini":    ("TFMini Plus", ["tfmini"]),
    "motor":     ("ESC and Motor on a Board", ["esc", "motor"]),
    "frame":     ("XLabs Shrike V2 200 mm", ["shrike"]),
    "lipo":      ("Lithium polymer battery 11.1", ["11.1"]),
    "frs_x8r":   ("FrSky X8R", ["x8r"]),
    "stm32f4":   ("STM32F4 Discovery 9067300323", ["discovery"]),
}

# Parts for which no freely-licensed photograph was found: drawn, not faked.
NO_PHOTO = {
    "tfluna":   "TF-Luna LiDAR - schematic only (no free photo)",
    "esc30":    "30 A ESC alone   - schematic only (no free photo)",
    "fs_ia6b":  "FS-iA6B Rx       - schematic only (no free photo)",
    "a7670":    "A7670 LTE modem  - schematic only (no free photo)",
    "gimbal":   "2-axis gimbal    - schematic only (no free photo)",
}


def find(query, must):
    url = ("https://commons.wikimedia.org/w/api.php?action=query&generator=search"
           "&gsrsearch=" + urllib.parse.quote("filetype:bitmap " + query) +
           "&gsrnamespace=6&gsrlimit=20&prop=imageinfo"
           "&iiprop=url|extmetadata|size&iiurlwidth=1000&format=json")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    d = json.load(urllib.request.urlopen(req, timeout=45))
    for p in d.get("query", {}).get("pages", {}).values():
        ii = p.get("imageinfo")
        if not ii or ii[0]["width"] < 500:
            continue
        if not all(m in p["title"].lower() for m in must):
            continue
        em = ii[0].get("extmetadata", {})
        lic = em.get("LicenseShortName", {}).get("value", "")
        if not GOOD.match(lic):
            continue
        return {
            "file": p["title"].replace("File:", ""),
            "licence": lic,
            "author": re.sub(r"<[^>]+>", "", em.get("Artist", {}).get("value", "")).strip(),
            "url": ii[0]["thumburl"],
            "page": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote("File:" + p["title"].replace(" ", "_").replace("File:", "")),
        }
    return None


def main():
    os.makedirs(OUT, exist_ok=True)
    credits = {}
    only = [a for a in sys.argv[1:] if not a.startswith("--")]
    for key, (query, must) in CURATED.items():
        if only and key not in only:
            continue
        dest = os.path.join(OUT, key + ".jpg")
        try:
            m = find(query, must)
        except Exception as e:
            print(f"SKIP  {key:10s} search: {type(e).__name__}: {str(e)[:60]}")
            continue
        if not m:
            print(f"SKIP  {key:10s} no free match for '{query}'")
            continue
        try:
            req = urllib.request.Request(m["url"], headers={"User-Agent": UA})
            data = urllib.request.urlopen(req, timeout=90).read()
            if len(data) < 8000:
                raise ValueError(f"{len(data)} bytes")
            open(dest, "wb").write(data)
        except Exception as e:
            print(f"SKIP  {key:10s} download: {type(e).__name__}")
            continue
        credits[key] = {"file": key + ".jpg", "title": m["file"],
                        "author": m["author"][:110], "licence": m["licence"],
                        "page": m["page"]}
        print(f"OK    {key:10s} {m['licence'][:12]:13s} {len(data)//1024:5d} KB  {m['file'][:56]}")
        time.sleep(0.9)
    if not only:
        json.dump(credits, open(META, "w"), indent=1, sort_keys=True)
        print(f"\n{len(credits)} photographs; {len(NO_PHOTO)} modules drawn instead:")
        for k, v in NO_PHOTO.items():
            print(f"      {k:10s} {v}")


if __name__ == "__main__":
    main()
