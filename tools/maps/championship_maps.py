#!/usr/bin/env python3
"""Generate two held-out, 40-store variants of Grand Basin."""

import argparse
import re
import zipfile
from pathlib import Path


def build_maps(source, output):
    maps = (
        ("Tight Basin", 0.65, 1.15, 1.20, 7),
        ("Broad Basin", 1.35, 0.90, 0.80, 19),
    )
    store_names = re.findall(
        r"(?m)^  - name: (.+)$", (source / "stores.yaml").read_text(encoding="utf-8"),
    )
    output.mkdir(parents=True, exist_ok=True)
    for name, capacity, population, prices, rotation in maps:
        rotated = store_names[rotation:] + store_names[:rotation]
        replacements = dict(zip(store_names, rotated))
        target = output / (name.lower().replace(" ", "-") + ".zip")
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(source.glob("*.yaml")):
                data = path.read_text(encoding="utf-8")
                for key, scale in (
                    ("capacityPerTick", capacity), ("population", population), ("pricePerUnit", prices),
                ):
                    data = re.sub(
                        rf"({key}: )(\d+)",
                        lambda m: m[1] + str(max(1, round(int(m[2]) * scale))),
                        data,
                    )
                if path.name == "map.yaml":
                    data = f"name: {name}\ndescription: Forty-store held-out championship map.\n"
                if path.name == "zones.yaml":
                    data = re.sub(
                        r"(?m)^(      - )(.+)$", lambda m: m[1] + replacements[m[2]], data,
                    )
                archive.writestr(zipfile.ZipInfo(path.name), data, zipfile.ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build_maps(Path(__file__).resolve().parent / "comp40", args.output)
