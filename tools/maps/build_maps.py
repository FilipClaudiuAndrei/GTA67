#!/usr/bin/env python3
"""Generate 3 diverse test maps (YAML sources + uploadable ZIP archives) in tools/maps/.

All 3 maps pass MapNumericValidator and differ substantially from the Default map:
  1. highprice-scarce.zip: 4 zones, 12 stores (ratio 1.33 > 1), 3 tight suppliers at ~2x prices (W=44)
  2. cheap-sprawl.zip:     12 zones (incl. 0-pop edge case), 32 stores (ratio 0.50), 11 suppliers at ~0.5x prices (W=11), small shelves
  3. tight-choke.zip:      5 zones, 18 stores (ratio 0.89), 1 bottleneck supplier (W=28), skewed shelves (80..600)
"""

from __future__ import annotations

import zipfile
from pathlib import Path

MAPS: dict[str, dict[str, str]] = {
    "highprice-scarce": {
        "map.yaml": """name: Highprice Scarce Basin
description: Contested 12-store map (ratio > 1) with 3 tight suppliers at ~2x default prices (mean 44).
""",
        "stores.yaml": """stores:
  - name: Caldera Junction
    shelfCapacity: 800
  - name: Obsidian Gate
    shelfCapacity: 650
  - name: Magma Exchange
    shelfCapacity: 600
  - name: Scoria Counter
    shelfCapacity: 550
  - name: Redspire Depot
    shelfCapacity: 600
  - name: Crimson Vault
    shelfCapacity: 550
  - name: Canyon Outpost
    shelfCapacity: 500
  - name: Ironwind Market
    shelfCapacity: 520
  - name: Gale Provisioner
    shelfCapacity: 480
  - name: Plateau Caravan
    shelfCapacity: 450
  - name: Dusthollow Post
    shelfCapacity: 260
  - name: Flatland Counter
    shelfCapacity: 250
""",
        "zones.yaml": """zones:
  - name: Obsidian Caldera
    population: 900
    stores:
      - Caldera Junction
      - Obsidian Gate
      - Magma Exchange
      - Scoria Counter
  - name: Redspire Canyon
    population: 750
    stores:
      - Caldera Junction
      - Redspire Depot
      - Crimson Vault
      - Canyon Outpost
  - name: Ironwind Plateau
    population: 600
    stores:
      - Ironwind Market
      - Gale Provisioner
      - Plateau Caravan
  - name: Dusthollow Flats
    population: 150
    stores:
      - Dusthollow Post
      - Flatland Counter
""",
        "suppliers.yaml": """suppliers:
  - name: Crown Spice Guild
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 38
    capacityPerTick: 450
  - name: Volcanic Extracts
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 44
    capacityPerTick: 550
  - name: Deepcore Syndicate
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 50
    capacityPerTick: 700
""",
    },
    "cheap-sprawl": {
        "map.yaml": """name: Cheap Sprawl Archipelago
description: Sprawl map with 12 zones (incl. 0-pop zone), 32 small-shelf stores (ratio 0.50), and 11 cheap suppliers (~0.5x prices, mean 11).
""",
        "stores.yaml": """stores:
  - name: Driftwood Hub
    shelfCapacity: 220
  - name: Coral Booth
    shelfCapacity: 150
  - name: Tidepool Shop
    shelfCapacity: 140
  - name: Kelp Counter
    shelfCapacity: 160
  - name: Saltmarsh Hub
    shelfCapacity: 210
  - name: Reed Market
    shelfCapacity: 150
  - name: Heron Post
    shelfCapacity: 140
  - name: Sandbar Stall
    shelfCapacity: 130
  - name: Pebble Depot
    shelfCapacity: 160
  - name: Shellfish Mart
    shelfCapacity: 150
  - name: Estuary Hub
    shelfCapacity: 200
  - name: Creek Counter
    shelfCapacity: 140
  - name: Lagoon Store
    shelfCapacity: 150
  - name: Mangrove Post
    shelfCapacity: 140
  - name: Reef Market
    shelfCapacity: 170
  - name: Breaker Stall
    shelfCapacity: 130
  - name: Gull Trading
    shelfCapacity: 150
  - name: Cove Hub
    shelfCapacity: 200
  - name: Jetty Shop
    shelfCapacity: 140
  - name: Harbor Shed
    shelfCapacity: 160
  - name: Lighthouse Post
    shelfCapacity: 150
  - name: Beacon Counter
    shelfCapacity: 130
  - name: Anchor Mart
    shelfCapacity: 160
  - name: Wharf Booth
    shelfCapacity: 140
  - name: Shoal Store
    shelfCapacity: 130
  - name: Atoll Hub
    shelfCapacity: 220
  - name: Palm Counter
    shelfCapacity: 150
  - name: Dune Hut
    shelfCapacity: 120
  - name: Surf Stall
    shelfCapacity: 140
  - name: Spray Market
    shelfCapacity: 150
  - name: Ghost Pier
    shelfCapacity: 120
  - name: Silent Quay
    shelfCapacity: 120
""",
        "zones.yaml": """zones:
  - name: Coral Atoll
    population: 280
    stores:
      - Driftwood Hub
      - Coral Booth
      - Tidepool Shop
  - name: Kelp Shallows
    population: 240
    stores:
      - Driftwood Hub
      - Kelp Counter
      - Saltmarsh Hub
  - name: Saltmarsh Reach
    population: 220
    stores:
      - Saltmarsh Hub
      - Reed Market
      - Heron Post
  - name: Sandbar Spit
    population: 180
    stores:
      - Sandbar Stall
      - Pebble Depot
      - Shellfish Mart
  - name: Estuary Crossing
    population: 250
    stores:
      - Estuary Hub
      - Creek Counter
      - Lagoon Store
  - name: Mangrove Bay
    population: 190
    stores:
      - Estuary Hub
      - Mangrove Post
      - Reef Market
  - name: Breaker Point
    population: 160
    stores:
      - Breaker Stall
      - Gull Trading
      - Cove Hub
  - name: Smuggler Cove
    population: 170
    stores:
      - Cove Hub
      - Jetty Shop
      - Harbor Shed
  - name: Beacon Head
    population: 110
    stores:
      - Lighthouse Post
      - Beacon Counter
      - Anchor Mart
  - name: Wharf District
    population: 90
    stores:
      - Wharf Booth
      - Shoal Store
      - Atoll Hub
  - name: Outer Surf
    population: 70
    stores:
      - Atoll Hub
      - Palm Counter
      - Dune Hut
      - Surf Stall
      - Spray Market
  - name: Ghost Atoll
    population: 0
    stores:
      - Ghost Pier
      - Silent Quay
""",
        "suppliers.yaml": """suppliers:
  - name: Brine Skiffs
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 9
    capacityPerTick: 320
  - name: Pearl Barges
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 9
    capacityPerTick: 340
  - name: Tide Runners
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 10
    capacityPerTick: 360
  - name: Kelp Hauling
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 10
    capacityPerTick: 380
  - name: Coral Freight
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 11
    capacityPerTick: 400
  - name: Salt Sloops
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 11
    capacityPerTick: 400
  - name: Lagoon Co-op
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 11
    capacityPerTick: 400
  - name: Reef Carriers
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 12
    capacityPerTick: 400
  - name: Cove Clippers
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 12
    capacityPerTick: 400
  - name: Beacon Fleet
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 13
    capacityPerTick: 400
  - name: Atoll Express
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 13
    capacityPerTick: 400
""",
    },
    "tight-choke": {
        "map.yaml": """name: Tight Choke Oasis
description: Single-supplier bottleneck map (1 supplier, price 28, cap 1100), 5 skewed zones, 18 stores with shelves from 80 to 600.
""",
        "stores.yaml": """stores:
  - name: Grand Oasis Plaza
    shelfCapacity: 600
  - name: Mirage Dome
    shelfCapacity: 550
  - name: Palm Arcade
    shelfCapacity: 500
  - name: Springhead Exchange
    shelfCapacity: 480
  - name: Oasis Bridge
    shelfCapacity: 450
  - name: Salt Terrace Hall
    shelfCapacity: 380
  - name: Brine Market
    shelfCapacity: 340
  - name: Crystal Stall
    shelfCapacity: 300
  - name: Ridge Junction
    shelfCapacity: 320
  - name: North Overlook
    shelfCapacity: 240
  - name: Cairn Counter
    shelfCapacity: 220
  - name: Shale Booth
    shelfCapacity: 200
  - name: East Well Post
    shelfCapacity: 180
  - name: Cistern Shop
    shelfCapacity: 160
  - name: Bucket Kiosk
    shelfCapacity: 120
  - name: South Gate
    shelfCapacity: 110
  - name: Tiny Caravan Stall
    shelfCapacity: 80
  - name: Pocket Spice Booth
    shelfCapacity: 80
""",
        "zones.yaml": """zones:
  - name: Grand Oasis
    population: 1200
    stores:
      - Grand Oasis Plaza
      - Mirage Dome
      - Palm Arcade
      - Springhead Exchange
      - Oasis Bridge
  - name: Salt Terraces
    population: 500
    stores:
      - Oasis Bridge
      - Salt Terrace Hall
      - Brine Market
      - Crystal Stall
  - name: North Ridge
    population: 300
    stores:
      - Ridge Junction
      - North Overlook
      - Cairn Counter
      - Shale Booth
  - name: East Well
    population: 200
    stores:
      - Ridge Junction
      - East Well Post
      - Cistern Shop
      - Bucket Kiosk
  - name: South Outpost
    population: 120
    stores:
      - South Gate
      - Tiny Caravan Stall
      - Pocket Spice Booth
""",
        "suppliers.yaml": """suppliers:
  - name: Monolith Drill Co
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 28
    capacityPerTick: 1100
""",
    },
}


def build_all(base_dir: Path) -> list[Path]:
    created: list[Path] = []
    for slug, files in MAPS.items():
        src_dir = base_dir / slug
        src_dir.mkdir(parents=True, exist_ok=True)
        zip_path = base_dir / f"{slug}.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for fname, content in files.items():
                (src_dir / fname).write_text(content, encoding="utf-8")
                zf.writestr(fname, content.encode("utf-8"))
        created.append(zip_path)
    return created


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    for p in build_all(here):
        print(f"Built {p.name}")
