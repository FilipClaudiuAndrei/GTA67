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
    "comp40": {
        "map.yaml": """name: Grand Basin 40
description: Hand-made 40-store competition-scale map (12 varied zones, 7 dual-zone hubs, shelves 140-650, 10 suppliers priced 16-29, total cap 6800).
""",
        "stores.yaml": """stores:
  - name: Citadel Hub
    shelfCapacity: 650
  - name: Imperial Spice Hall
    shelfCapacity: 540
  - name: Golden Spire Market
    shelfCapacity: 480
  - name: Royal Caravan Post
    shelfCapacity: 420
  - name: Narrow Alley Stall
    shelfCapacity: 160
  - name: Saffron Exchange
    shelfCapacity: 500
  - name: Velvet Dune Depot
    shelfCapacity: 440
  - name: Amber Arcade
    shelfCapacity: 380
  - name: East Archway Hub
    shelfCapacity: 600
  - name: Sunstone Vault
    shelfCapacity: 460
  - name: Ochre Trading Post
    shelfCapacity: 390
  - name: Mirage Terrace
    shelfCapacity: 320
  - name: Canyon Crossing
    shelfCapacity: 580
  - name: Redrock Outfitter
    shelfCapacity: 420
  - name: Crimson Supply
    shelfCapacity: 360
  - name: Copper Ridge Mart
    shelfCapacity: 280
  - name: Windgap Exchange
    shelfCapacity: 400
  - name: Gale Caravan Post
    shelfCapacity: 340
  - name: Dustpass Counter
    shelfCapacity: 180
  - name: Saltpan Junction
    shelfCapacity: 520
  - name: Brine Market Hall
    shelfCapacity: 380
  - name: Crystal Basin Shop
    shelfCapacity: 320
  - name: Alkali Depot
    shelfCapacity: 260
  - name: Palm Springs Mart
    shelfCapacity: 380
  - name: Springhead Bazaar
    shelfCapacity: 340
  - name: Emerald Well Hub
    shelfCapacity: 500
  - name: Jade Lantern Post
    shelfCapacity: 350
  - name: Terrace Spice Shop
    shelfCapacity: 300
  - name: Steppe Provisioner
    shelfCapacity: 240
  - name: Ridgeway Bridge
    shelfCapacity: 460
  - name: Obsidian Counter
    shelfCapacity: 310
  - name: Basalt Trading Co
    shelfCapacity: 280
  - name: Flint Mesa Market
    shelfCapacity: 240
  - name: Whispering Tent
    shelfCapacity: 260
  - name: Starlight Caravan
    shelfCapacity: 240
  - name: Dune Crest Hub
    shelfCapacity: 400
  - name: Drywell Outpost
    shelfCapacity: 220
  - name: Cistern Kiosk
    shelfCapacity: 140
  - name: North Well Shop
    shelfCapacity: 280
  - name: South Well Shop
    shelfCapacity: 250
""",
        "zones.yaml": """zones:
  - name: Grand Citadel
    population: 960
    stores:
      - Citadel Hub
      - Imperial Spice Hall
      - Golden Spire Market
      - Royal Caravan Post
      - Narrow Alley Stall
  - name: Saffron Quarter
    population: 840
    stores:
      - Citadel Hub
      - Saffron Exchange
      - Velvet Dune Depot
      - Amber Arcade
      - East Archway Hub
  - name: Sunstone Basin
    population: 720
    stores:
      - East Archway Hub
      - Sunstone Vault
      - Ochre Trading Post
      - Mirage Terrace
  - name: Red Canyon
    population: 680
    stores:
      - Canyon Crossing
      - Redrock Outfitter
      - Crimson Supply
      - Copper Ridge Mart
  - name: Windgap Pass
    population: 600
    stores:
      - Canyon Crossing
      - Windgap Exchange
      - Gale Caravan Post
      - Dustpass Counter
  - name: Saltpan Flats
    population: 560
    stores:
      - Saltpan Junction
      - Brine Market Hall
      - Crystal Basin Shop
      - Alkali Depot
  - name: Oasis Crescent
    population: 520
    stores:
      - Saltpan Junction
      - Palm Springs Mart
      - Springhead Bazaar
      - Emerald Well Hub
  - name: Jade Terraces
    population: 460
    stores:
      - Emerald Well Hub
      - Jade Lantern Post
      - Terrace Spice Shop
      - Steppe Provisioner
  - name: Obsidian Ridge
    population: 420
    stores:
      - Ridgeway Bridge
      - Obsidian Counter
      - Basalt Trading Co
      - Flint Mesa Market
  - name: Whispering Dunes
    population: 360
    stores:
      - Ridgeway Bridge
      - Whispering Tent
      - Starlight Caravan
      - Dune Crest Hub
  - name: Drywell Frontier
    population: 280
    stores:
      - Dune Crest Hub
      - Drywell Outpost
      - Cistern Kiosk
  - name: Twin Wells Oasis
    population: 200
    stores:
      - North Well Shop
      - South Well Shop
""",
        "suppliers.yaml": """suppliers:
  - name: Deepwell Drills
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 16
    capacityPerTick: 360
  - name: Sandspring Co-op
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 17
    capacityPerTick: 420
  - name: Mirage Spice Guild
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 18
    capacityPerTick: 480
  - name: Amber Caravan Co
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 20
    capacityPerTick: 600
  - name: Sunstone Freight
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 21
    capacityPerTick: 660
  - name: Redrock Carriers
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 22
    capacityPerTick: 720
  - name: Saltwind Syndicate
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 24
    capacityPerTick: 780
  - name: Basalt Logistics
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 26
    capacityPerTick: 860
  - name: Dune Horizon Trade
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 27
    capacityPerTick: 920
  - name: Ironcrest Combine
    productCategory: PRODUCE
    qualityTier: STANDARD
    pricePerUnit: 29
    capacityPerTick: 1000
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
