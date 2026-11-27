#!/usr/bin/env python3
"""Fetch freely-licensed module photographs for the thesis hardware plates.

Two sources are tried for each module:

  1. Openverse (https://api.openverse.org) -- aggregates Flickr, Wikimedia.
  2. Wikimedia Commons search, with a mandatory title filter.

Only redistributable licences are accepted: CC0, Public Domain, CC BY,
CC BY-SA (any version). CC BY-NC*, CC BY-ND* and all-rights-reserved are
rejected so the thesis stays publishable.

Each accepted image is recorded in figures/hardware/credits.json with its
title, author, licence and landing page, so every plate can be attributed.

Usage:
    python3 fetch_hardware_photos.py                # fetch missing entries
    python3 fetch_hardware_photos.py --redownload   # re-fetch everything
    python3 fetch_hardware_photos.py --list         # dry run
"""

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, "..", "figures", "hardware"))
META = os.path.join(OUT, "credits.json")
UA = "thesis-build/1.0 (academic research; mailto:research@example.edu)"

GOOD_LIC = re.compile(r"^(cc0|pdm|public domain|pd|by|by-sa)$", re.I)

# key: (openverse query, title keywords, [commons queries], commons keywords)
TARGETS = {
    "pico_w": ("Raspberry Pi Pico W", ["pico"], ["Raspberry Pi Pico W"], ["pico"]),
    "pizero2w": ("Raspberry Pi Zero 2 W", ["zero", "2"], [], []),
    "pixhawk": ("Pixhawk", ["pixhawk"], ["Pixhawk"], ["pixhawk"]),
    "mpu6050": ("GY-521 MPU-6050", ["mpu"], ["MPU-6050"], ["mpu"]),
    "ina219": ("INA219", ["ina219"], ["INA219"], ["ina219"]),
    "bmp280": ("BMP280 sensor", ["bmp280"], ["BMP280"], ["bmp280"]),
    "gps_ublox": ("u-blox NEO GPS", ["ublox", "neo"], ["Ublox NEO"], ["neo"]),
    "tfmini": ("TFMini Plus LiDAR", ["tfmini"], ["TFmini"], ["tfmini"]),
    "esc": (
        "ESC brushless speed controller",
        ["esc"],
        ["brushless motor"],
        ["brushless", "motor"],
    ),
    "lipo": ("LiPo battery", ["lipo"], [], []),
    "gimbal": ("DJI Ronin camera gimbal", ["gimbal"], ["Camera gimbal"], ["gimbal"]),
    "frame": (
        "quadcopter frame",
        ["frame"],
        ["XLabs Shrike quadcopter frame"],
        ["frame"],
    ),
    "frs_x8r": ("FrSky X8R", ["x8r"], ["FrSky X8R"], ["x8r"]),
    "stm32f4": (
        "STM32F4 Discovery",
        ["discovery"],
        ["STM32F4 Discovery"],
        ["discovery"],
    ),
    "nucleo": ("STM32 Nucleo", ["nucleo"], [], []),
    "rpi4": ("Raspberry Pi 4", ["raspberry", "pi", "4"], [], []),
}


def http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    return json.load(urllib.request.urlopen(req, timeout=45))


def openverse(query, n=20):
    url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(
        {"q": query, "page_size": n}
    )
    try:
        return http_json(url).get("results", [])
    except Exception as e:
        print(f"   openverse: {type(e).__name__}: {str(e)[:60]}")
        return []


def commons(query, must, n=20):
    url = (
        "https://commons.wikimedia.org/w/api.php?action=query&generator=search"
        "&gsrsearch="
        + urllib.parse.quote("filetype:bitmap " + query)
        + f"&gsrnamespace=6&gsrlimit={n}&prop=imageinfo"
        "&iiprop=url|extmetadata|size&iiurlwidth=900&format=json"
    )
    try:
        d = http_json(url)
    except Exception as e:
        print(f"   commons: {type(e).__name__}: {str(e)[:60]}")
        return []
    out = []
    for p in d.get("query", {}).get("pages", {}).values():
        ii = p.get("imageinfo")
        if not ii or ii[0]["width"] < 500:
            continue
        t = p["title"].lower()
        if not all(m in t for m in must):
            continue
        em = ii[0].get("extmetadata", {})
        out.append(
            {
                "title": p["title"].replace("File:", ""),
                "licence": em.get("LicenseShortName", {}).get("value", ""),
                "author": re.sub(
                    r"<[^>]+>", "", em.get("Artist", {}).get("value", "")
                ).strip(),
                "url": ii[0]["thumburl"],
                "page": "https://commons.wikimedia.org/wiki/"
                + urllib.parse.quote(p["title"].replace(" ", "_")),
            }
        )
    return out


def ok(lic):
    lic = (lic or "").strip()
    return bool(GOOD_LIC.match(lic.replace("CC ", "")))


def download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    data = urllib.request.urlopen(req, timeout=90).read()
    if len(data) < 8000:
        raise ValueError(f"only {len(data)} bytes")
    open(dest, "wb").write(data)
    return len(data)


def main():
    os.makedirs(OUT, exist_ok=True)
    credits = json.load(open(META)) if os.path.exists(META) else {}
    listing = "--list" in sys.argv
    redo = "--redownload" in sys.argv
    for key, (q, kw, cq, ckw) in TARGETS.items():
        dest = os.path.join(OUT, key + ".jpg")
        if os.path.exists(dest) and key in credits and not redo:
            print(f"SKIP  {key:11s} present")
            continue
        cands = []
        for r in openverse(q):
            cands.append(
                {
                    "title": r.get("title") or "",
                    "licence": "CC0"
                    if (r.get("license") or "").lower() == "cc0"
                    else "CC " + (r.get("license") or "").upper(),
                    "author": r.get("creator") or "",
                    "url": r.get("url"),
                    "page": r.get("foreign_landing_url") or "",
                }
            )
        for query in cq:
            cands += commons(query, ckw)
            time.sleep(1.2)
        pickd = None
        for c in cands:
            if (
                c["title"]
                and all(k in c["title"].lower() for k in kw)
                and ok(c["licence"].replace("CC ", ""))
                and c["url"]
            ):
                pickd = c
                break
        if not pickd:
            print(f"SKIP  {key:11s} no freely-licensed match for '{q}'")
            continue
        if listing:
            print(f"WOULD {key:11s} {pickd['licence'][:12]:13s} {pickd['title'][:60]}")
            continue
        try:
            size = download(pickd["url"], dest)
        except Exception as e:
            print(f"SKIP  {key:11s} download: {type(e).__name__}: {str(e)[:60]}")
            continue
        credits[key] = {
            "file": key + ".jpg",
            "title": pickd["title"],
            "author": pickd["author"][:100],
            "licence": pickd["licence"],
            "page": pickd["page"],
        }
        print(
            f"OK    {key:11s} {pickd['licence'][:12]:13s} {size // 1024:5d} KB  {pickd['title'][:55]}"
        )
    if not listing:
        json.dump(credits, open(META, "w"), indent=1, sort_keys=True)
        print(f"\n{len(credits)} images recorded")


if __name__ == "__main__":
    main()
