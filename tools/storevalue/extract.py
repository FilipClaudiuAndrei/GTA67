#!/usr/bin/env python3
"""Extract per-store (and cross-map team-sum) datasets from Spice Rush game logs.

Read-only on tools/results/ and map YAML directories; tolerates half-written
trailing lines while a live league run (e.g. night2e) is still writing.
Every feature is map-relative (ratios, shares, ranks) — zero store names, IDs,
or absolute populations are used as model features.
"""

from __future__ import annotations

import csv
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SupplierSpec:
    name: str
    price_per_unit: int
    capacity_per_tick: int


@dataclass(frozen=True)
class ZoneSpec:
    name: str
    population: int
    stores: tuple[str, ...]


@dataclass(frozen=True)
class MapSpec:
    name: str
    stores: dict[str, int]  # store_name -> shelfCapacity
    zones: tuple[ZoneSpec, ...]
    suppliers: tuple[SupplierSpec, ...]

    @property
    def store_zones(self) -> dict[str, list[ZoneSpec]]:
        by_store: dict[str, list[ZoneSpec]] = {s: [] for s in self.stores}
        for z in self.zones:
            for s in z.stores:
                if s in by_store:
                    by_store[s].append(z)
        return by_store


def parse_stores_yaml(path: Path) -> dict[str, int]:
    stores: dict[str, int] = {}
    cur_name: str | None = None
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        m_name = re.match(r"^-\s*name:\s*(.+?)\s*$", line)
        if m_name:
            cur_name = m_name.group(1).strip().strip('"').strip("'")
            continue
        m_shelf = re.match(r"^shelfCapacity:\s*(\d+)\s*$", line)
        if m_shelf and cur_name is not None:
            stores[cur_name] = int(m_shelf.group(1))
    return stores


def parse_zones_yaml(path: Path) -> tuple[ZoneSpec, ...]:
    zones: list[ZoneSpec] = []
    cur_name: str | None = None
    cur_pop: int = 0
    cur_stores: list[str] = []
    in_stores = False
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m_name = re.match(r"^\s{2}-\s*name:\s*(.+?)\s*$", raw)
        if m_name:
            if cur_name is not None:
                zones.append(ZoneSpec(cur_name, cur_pop, tuple(cur_stores)))
            cur_name = m_name.group(1).strip().strip('"').strip("'")
            cur_pop = 0
            cur_stores = []
            in_stores = False
            continue
        m_pop = re.match(r"^\s*population:\s*(\d+)\s*$", raw)
        if m_pop:
            cur_pop = int(m_pop.group(1))
            in_stores = False
            continue
        if re.match(r"^\s*stores:\s*$", raw):
            in_stores = True
            continue
        if in_stores:
            m_st = re.match(r"^\s*-\s*(.+?)\s*$", raw)
            if m_st:
                cur_stores.append(m_st.group(1).strip().strip('"').strip("'"))
    if cur_name is not None:
        zones.append(ZoneSpec(cur_name, cur_pop, tuple(cur_stores)))
    return tuple(zones)


def parse_suppliers_yaml(path: Path) -> tuple[SupplierSpec, ...]:
    sups: list[SupplierSpec] = []
    cur_name: str | None = None
    cur_price = 0
    cur_cap = 0
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        m_name = re.match(r"^-\s*name:\s*(.+?)\s*$", line)
        if m_name:
            if cur_name is not None:
                sups.append(SupplierSpec(cur_name, cur_price, cur_cap))
            cur_name = m_name.group(1).strip().strip('"').strip("'")
            cur_price = 0
            cur_cap = 0
            continue
        m_p = re.match(r"^pricePerUnit:\s*(\d+)\s*$", line)
        if m_p:
            cur_price = int(m_p.group(1))
            continue
        m_c = re.match(r"^capacityPerTick:\s*(\d+)\s*$", line)
        if m_c:
            cur_cap = int(m_c.group(1))
            continue
    if cur_name is not None:
        sups.append(SupplierSpec(cur_name, cur_price, cur_cap))
    return tuple(sups)


def load_map_from_dir(name: str, folder: Path) -> MapSpec:
    return MapSpec(
        name=name,
        stores=parse_stores_yaml(folder / "stores.yaml"),
        zones=parse_zones_yaml(folder / "zones.yaml"),
        suppliers=parse_suppliers_yaml(folder / "suppliers.yaml"),
    )


def load_all_maps(repo_root: Path) -> dict[str, MapSpec]:
    maps: dict[str, MapSpec] = {}
    default_dir = repo_root / "game-server" / "src" / "main" / "resources" / "config"
    if (default_dir / "stores.yaml").is_file():
        maps["Default"] = load_map_from_dir("Default", default_dir)
    maps_root = repo_root / "tools" / "maps"
    if maps_root.is_dir():
        for sub in sorted(maps_root.iterdir()):
            if sub.is_dir() and (sub / "stores.yaml").is_file():
                maps[sub.name] = load_map_from_dir(sub.name, sub)
    return maps


def identify_map(store_names: set[str], maps: dict[str, MapSpec]) -> MapSpec | None:
    best: MapSpec | None = None
    best_overlap = 0
    for m in maps.values():
        overlap = len(store_names & set(m.stores.keys()))
        if overlap > best_overlap:
            best_overlap = overlap
            best = m
    if best is not None and best_overlap >= max(1, min(3, len(store_names))):
        return best
    return None


def compute_spicebot_econ(
    suppliers: tuple[SupplierSpec, ...],
    playing_ticks: int,
    *,
    duration_fraction: float = 0.1,
    cancel_penalty: float = 0.2,
    cancel_and_roll: bool = False,
    elasticity_k: float = 3.0,
    demand_per_cust: float = 1.5,
) -> dict[str, float]:
    """Exact Python port of SpiceStrategy.computeEcon (spicebot/internal/strategy/spice.go)."""
    if not suppliers:
        return {"W": 0.0, "R": 0.0, "cMin": 0.0, "cEff": 0.0, "pStar": 0.0, "unitsPC": 0.0, "D": 2}
    prices = [float(s.price_per_unit) for s in suppliers]
    w_price = sum(prices) / len(prices)
    c_min = min(prices)
    r_price = elasticity_k * w_price
    d_max = int(max(2, math.floor(float(playing_ticks) * duration_fraction)))
    if d_max >= 3 and cancel_and_roll:
        cf = (d_max - 2.0 * (1.0 - cancel_penalty)) / (d_max - 2.0)
    elif d_max >= 2:
        cf = d_max / (d_max - 1.0)
    else:
        cf = 1e9
    c_eff = c_min * cf
    p_star = (r_price + c_eff) / 2.0
    units_pc = demand_per_cust * max(0.0, 1.0 - p_star / r_price) if r_price > 0 else 0.0
    return {
        "W": w_price,
        "R": r_price,
        "cMin": c_min,
        "cEff": c_eff,
        "pStar": p_star,
        "unitsPC": units_pc,
        "D": float(d_max),
    }


def compute_map_store_features(
    map_spec: MapSpec,
    n_teams: int,
    playing_ticks: int,
    *,
    max_stores_per_team: int = 2,
) -> dict[str, dict[str, float]]:
    """Compute all map-relative static/auction-time features for every store on map_spec."""
    n_stores = len(map_spec.stores)
    if n_stores == 0 or n_teams <= 0:
        return {}
    ownable = min(float(n_stores), float(n_teams * max_stores_per_team))
    f_own = ownable / float(n_stores)
    total_pop = float(sum(z.population for z in map_spec.zones))
    avg_cust = total_pop / ownable if ownable > 0 else 0.0

    econ = compute_spicebot_econ(map_spec.suppliers, playing_ticks)
    units_pc = econ["unitsPC"]
    u_avg = avg_cust * units_pc

    total_sup_cap = float(sum(s.capacity_per_tick for s in map_spec.suppliers))
    map_demand_supply_ratio = (total_pop * units_pc) / total_sup_cap if total_sup_cap > 0 else 0.0

    store_zones = map_spec.store_zones
    raw_pop_share: dict[str, float] = {}
    raw_zone_total_pop: dict[str, float] = {}
    raw_avg_zone_stores: dict[str, float] = {}
    raw_min_zone_stores: dict[str, float] = {}
    raw_shelf: dict[str, float] = {}
    raw_shelf_vs_zone: dict[str, float] = {}
    raw_eff_pop_shelf: dict[str, float] = {}
    raw_cust_spicebot: dict[str, float] = {}
    raw_u_store: dict[str, float] = {}

    for sname, shelf in map_spec.stores.items():
        zs = store_zones.get(sname, [])
        raw_shelf[sname] = float(shelf)
        pop_share = 0.0
        z_tot_pop = 0.0
        eff_pop_shelf = 0.0
        cust_sb = 0.0
        zone_store_counts: list[int] = []
        zone_shelf_ratios: list[float] = []
        for z in zs:
            k = len(z.stores)
            if k <= 0:
                continue
            zone_store_counts.append(k)
            pop_share += float(z.population) / float(k)
            z_tot_pop += float(z.population)
            z_shelf_sum = float(sum(map_spec.stores.get(st, 0) for st in z.stores))
            z_shelf_mean = z_shelf_sum / float(k)
            if z_shelf_mean > 0:
                zone_shelf_ratios.append(float(shelf) / z_shelf_mean)
            if z_shelf_sum > 0:
                eff_pop_shelf += float(z.population) * (float(shelf) / z_shelf_sum)
            # Exact spicebot auction.go formula using zones[].storeIds
            rivals_exp = float(k - 1) * f_own
            cust_sb += float(z.population) / (1.0 + rivals_exp)

        raw_pop_share[sname] = pop_share
        raw_zone_total_pop[sname] = z_tot_pop
        raw_avg_zone_stores[sname] = (
            sum(zone_store_counts) / len(zone_store_counts) if zone_store_counts else 0.0
        )
        raw_min_zone_stores[sname] = float(min(zone_store_counts)) if zone_store_counts else 0.0
        raw_shelf_vs_zone[sname] = (
            sum(zone_shelf_ratios) / len(zone_shelf_ratios) if zone_shelf_ratios else 1.0
        )
        raw_eff_pop_shelf[sname] = eff_pop_shelf
        raw_cust_spicebot[sname] = cust_sb
        u_st = cust_sb * units_pc
        if shelf > 0 and u_st > float(shelf):
            u_st = float(shelf)
        raw_u_store[sname] = u_st

    def _mean(d: dict[str, float]) -> float:
        return sum(d.values()) / len(d) if d else 1.0

    m_pop_share = _mean(raw_pop_share)
    m_shelf = _mean(raw_shelf)
    m_z_tot = _mean(raw_zone_total_pop)
    m_z_stores = _mean(raw_avg_zone_stores)
    m_eff_pop_shelf = _mean(raw_eff_pop_shelf)
    m_u_store = _mean(raw_u_store)

    out: dict[str, dict[str, float]] = {}
    for sname, shelf in map_spec.stores.items():
        zs = store_zones.get(sname, [])
        higher = sum(1 for o in map_spec.stores if raw_pop_share[o] > raw_pop_share[sname])
        static_rank_frac = float(higher) / float(n_stores)

        sb_rel = (raw_u_store[sname] / u_avg) if u_avg > 0 else (raw_cust_spicebot[sname] / avg_cust if avg_cust > 0 else 0.0)
        sb_rel_shrunk = 1.0 + 0.6 * (sb_rel - 1.0)

        uncapped_u = raw_cust_spicebot[sname] * units_pc
        shelf_demand_ratio = min(2.0, float(shelf) / uncapped_u) if uncapped_u > 0 else 2.0
        shelf_binding_frac = max(0.0, 1.0 - float(shelf) / uncapped_u) if uncapped_u > 0 else 0.0

        out[sname] = {
            "zone_pop_share_rel": raw_pop_share[sname] / m_pop_share if m_pop_share > 0 else 1.0,
            "shelf_rel": raw_shelf[sname] / m_shelf if m_shelf > 0 else 1.0,
            "num_zones": float(len(zs)),
            "zone_total_pop_rel": raw_zone_total_pop[sname] / m_z_tot if m_z_tot > 0 else 1.0,
            "avg_zone_stores_rel": raw_avg_zone_stores[sname] / m_z_stores if m_z_stores > 0 else 1.0,
            "min_zone_stores": raw_min_zone_stores[sname],
            "shelf_vs_zone_avg": raw_shelf_vs_zone[sname],
            "eff_pop_shelf_rel": raw_eff_pop_shelf[sname] / m_eff_pop_shelf if m_eff_pop_shelf > 0 else 1.0,
            "shelf_demand_ratio": shelf_demand_ratio,
            "shelf_binding_frac": shelf_binding_frac,
            "capped_units_rel": raw_u_store[sname] / m_u_store if m_u_store > 0 else 1.0,
            "spicebot_rel": sb_rel,
            "spicebot_rel_shrunk": sb_rel_shrunk,
            "static_rank_frac": static_rank_frac,
            "teams_per_store": float(n_teams) / float(n_stores),
            "game_length_rel": float(playing_ticks) / 500.0,
            "map_demand_supply_ratio": map_demand_supply_ratio,
        }
    return out


@dataclass
class AuctionRoundInfo:
    round_num: int
    store_name: str
    winner: str  # "" if unsold
    bid: int


def parse_server_auctions(run_dir: Path) -> dict[int, tuple[int, list[AuctionRoundInfo]]]:
    """Parse game-server-*.log in run_dir -> {game_index: (n_teams, [AuctionRoundInfo...])}."""
    by_game: dict[int, tuple[int, list[AuctionRoundInfo]]] = {}
    re_start = re.compile(r"game auction started: id=(\d+) name=\S+-g(\d+) teams=(\d+)")
    re_close = re.compile(r"auction round (\d+) closing: store=(.+?) winner=(.+?) bid=(\d+)")
    re_unsold = re.compile(r"auction round (\d+) closing: store=(.+?) (?:unsold|winner=null|winner=NONE)")

    for gl in sorted(run_dir.glob("game-server*.log")):
        cur_gidx: int | None = None
        cur_teams = 0
        cur_rounds: list[AuctionRoundInfo] = []
        with gl.open("r", encoding="utf-8", errors="replace") as f:
            for ln in f:
                if "auction" not in ln:
                    continue
                ms = re_start.search(ln)
                if ms:
                    if cur_gidx is not None and cur_rounds:
                        by_game[cur_gidx] = (cur_teams, cur_rounds)
                    cur_gidx = int(ms.group(2))
                    cur_teams = int(ms.group(3))
                    cur_rounds = []
                    continue
                if cur_gidx is None:
                    continue
                mc = re_close.search(ln)
                if mc:
                    w = mc.group(3).strip()
                    if w.lower() in ("null", "none", ""):
                        w = ""
                    cur_rounds.append(
                        AuctionRoundInfo(
                            round_num=int(mc.group(1)),
                            store_name=mc.group(2).strip(),
                            winner=w,
                            bid=int(mc.group(4)),
                        )
                    )
                    continue
                mu = re_unsold.search(ln)
                if mu:
                    cur_rounds.append(
                        AuctionRoundInfo(
                            round_num=int(mu.group(1)),
                            store_name=mu.group(2).strip(),
                            winner="",
                            bid=0,
                        )
                    )
        if cur_gidx is not None and cur_rounds:
            by_game[cur_gidx] = (cur_teams, cur_rounds)
    return by_game


def parse_bot_version_map(run_dir: Path) -> dict[str, str]:
    """Map spicebot params_hash -> readable version name from bot_logs/ headers."""
    hash2name: dict[str, str] = {}
    bl_dir = run_dir / "bot_logs"
    if not bl_dir.is_dir():
        return hash2name
    re_p = re.compile(r'msg=params hash=(\w+) file=(\S*) persona="?(\w*)')
    for p in bl_dir.glob("*.log"):
        try:
            with p.open("r", encoding="utf-8", errors="replace") as fh:
                head = fh.read(8192)
        except OSError:
            continue
        m = re_p.search(head)
        if m:
            fname = m.group(2).strip('"')
            name = Path(fname).stem if fname else (m.group(3) or "default")
            hash2name[m.group(1)] = name
    return hash2name


def read_completed_scores(run_dir: Path) -> dict[int, dict[str, dict[str, Any]]]:
    """Read scores.csv -> {game_index: {team_name: row}} tolerating truncated trailing lines."""
    sc_path = run_dir / "scores.csv"
    out: dict[int, dict[str, dict[str, Any]]] = defaultdict(dict)
    if not sc_path.is_file():
        return out
    with sc_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        for row in csv.DictReader(f):
            if not row or None in row:
                continue
            try:
                gi = int(row["game_index"])
                score = int(float(row["score"]))
                rev = int(float(row["total_revenue"]))
                owned = int(row["owned_stores"])
                ticks = int(row["ticks_logged"])
                tname = row["team_name"].strip()
            except (KeyError, ValueError, TypeError):
                continue
            if not tname:
                continue
            out[gi][tname] = {
                "game_index": gi,
                "team_name": tname,
                "bot_type": (row.get("bot_type") or "").strip(),
                "bot_strategy": (row.get("bot_strategy") or "").strip(),
                "persona": (row.get("persona") or "").strip(),
                "params_hash": (row.get("params_hash") or "").strip(),
                "rank": int(row["rank"]) if row.get("rank") else 0,
                "score": score,
                "balance": int(float(row["balance"])) if row.get("balance") else 0,
                "total_revenue": rev,
                "inventory_value": int(float(row["inventory_value"])) if row.get("inventory_value") else 0,
                "contract_refund_value": int(float(row["contract_refund_value"])) if row.get("contract_refund_value") else 0,
                "owned_stores": owned,
                "ticks_logged": ticks,
                "matchup_label": (row.get("matchup_label") or "").strip(),
            }
    return out


def attribute_team_supply_spend(
    team_score: int,
    starting_balance: int,
    team_auction_paid: int,
    team_revenue: int,
    store_revs: dict[str, int],
    store_units: dict[str, float],
) -> dict[str, tuple[float, float]]:
    """Split team net supply spend across its owned stores -> {store: (supply_spend, op_profit)}.

    Identity: team_op_profit = team_score - starting_balance + team_auction_paid
              team_net_supply = team_revenue - team_op_profit
    Split proportionally to store units sold (fallback: store revenue if units == 0).
    Guarantees sum(op_profit) == team_op_profit to floating-point precision.
    """
    team_op_profit = float(team_score - starting_balance + team_auction_paid)
    team_net_supply = float(team_revenue) - team_op_profit

    total_u = sum(max(0.0, store_units.get(s, 0.0)) for s in store_revs)
    total_r = sum(max(0.0, float(v)) for v in store_revs.values())
    n = len(store_revs)
    out: dict[str, tuple[float, float]] = {}
    for s, rev in store_revs.items():
        if total_u > 0:
            w = max(0.0, store_units.get(s, 0.0)) / total_u
        elif total_r > 0:
            w = max(0.0, float(rev)) / total_r
        else:
            w = 1.0 / n if n > 0 else 0.0
        sup = team_net_supply * w
        out[s] = (sup, float(rev) - sup)
    return out


def extract_store_rows_for_run(
    run_dir: Path,
    maps: dict[str, MapSpec],
    *,
    starting_balance: int = 100000,
) -> list[dict[str, Any]]:
    """Extract exact per-store rows from a run that has scores.csv + stores_ticks.csv."""
    st_path = run_dir / "stores_ticks.csv"
    if not st_path.is_file():
        return []
    scores_by_game = read_completed_scores(run_dir)
    if not scores_by_game:
        return []
    auctions_by_game = parse_server_auctions(run_dir)
    hash2name = parse_bot_version_map(run_dir)

    # Stream stores_ticks.csv once: accumulate units_sold and final row per (game_index, store_name)
    prev_rev: dict[tuple[int, str], int] = {}
    units_sold: dict[tuple[int, str], float] = defaultdict(float)
    final_store: dict[tuple[int, str], dict[str, Any]] = {}
    max_tick_by_game: dict[int, int] = defaultdict(int)
    stores_in_game: dict[int, set[str]] = defaultdict(set)

    with st_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        for row in csv.DictReader(f):
            if not row or None in row:
                continue
            try:
                gi = int(row["game_index"])
                if gi not in scores_by_game:
                    continue
                tk = int(row["tick"])
                sn = row["store_name"].strip()
                owner = row["owner_team"].strip()
                rev = int(float(row["total_revenue"]))
                price = int(float(row["price"])) if row.get("price") else 0
                rating = float(row["rating"]) if row.get("rating") else 3.0
                inv = int(float(row["inventory"])) if row.get("inventory") else 0
            except (KeyError, ValueError, TypeError):
                continue
            if not sn or not owner:
                continue
            key = (gi, sn)
            drev = rev - prev_rev.get(key, 0)
            if drev > 0 and price > 0:
                units_sold[key] += float(drev) / float(price)
            prev_rev[key] = rev
            if tk > max_tick_by_game[gi]:
                max_tick_by_game[gi] = tk
            stores_in_game[gi].add(sn)
            final_store[key] = {
                "tick": tk,
                "store_name": sn,
                "owner_team": owner,
                "total_revenue": rev,
                "final_rating": rating,
                "final_price": price,
                "final_inv": inv,
            }

    run_id = run_dir.name
    rows: list[dict[str, Any]] = []

    for gi in sorted(scores_by_game.keys()):
        if gi not in stores_in_game or not stores_in_game[gi]:
            continue
        team_scores = scores_by_game[gi]
        map_spec = identify_map(stores_in_game[gi], maps)
        if map_spec is None:
            continue
        playing_ticks = max(max_tick_by_game[gi], max((r["ticks_logged"] for r in team_scores.values()), default=0))
        if playing_ticks <= 0:
            continue

        # Auction metadata (round order, price paid, rival owners in zones)
        n_teams = len(team_scores)
        auc_info: dict[str, AuctionRoundInfo] = {}
        total_rounds = len(map_spec.stores)
        if gi in auctions_by_game:
            _, rounds = auctions_by_game[gi]
            total_rounds = max(len(rounds), 1)
            for ar in rounds:
                auc_info[ar.store_name] = ar

        static_feats = compute_map_store_features(map_spec, n_teams, playing_ticks)
        store_zones = map_spec.store_zones

        # Map every owned store in this game -> owner_team
        owner_of: dict[str, str] = {}
        for sn in stores_in_game[gi]:
            owner_of[sn] = final_store[(gi, sn)]["owner_team"]

        # Attribute team supply spend across its owned stores
        stores_by_team: dict[str, list[str]] = defaultdict(list)
        for sn, ow in owner_of.items():
            stores_by_team[ow].append(sn)

        store_profit_map: dict[str, tuple[float, float]] = {}
        for tname, s_list in stores_by_team.items():
            trow = team_scores.get(tname)
            if trow is None:
                continue
            t_auc = sum(auc_info[s].bid for s in s_list if s in auc_info)
            s_revs = {s: final_store[(gi, s)]["total_revenue"] for s in s_list}
            s_units = {s: units_sold[(gi, s)] for s in s_list}
            # Note: team_revenue in scores.csv equals sum(s_revs)
            t_rev = sum(s_revs.values())
            store_profit_map.update(
                attribute_team_supply_spend(
                    trow["score"], starting_balance, t_auc, t_rev, s_revs, s_units
                )
            )

        # Compute game-level mean revenue and mean operating profit across owned stores
        all_profs = [store_profit_map[s][1] for s in owner_of if s in store_profit_map]
        all_revs = [float(final_store[(gi, s)]["total_revenue"]) for s in owner_of]
        if not all_profs:
            continue
        mean_prof_all = sum(all_profs) / len(all_profs)
        mean_rev_all = sum(all_revs) / len(all_revs) if all_revs else 1.0

        # Also mean over competent spicebot:C owned stores in this game
        sb_profs = [
            store_profit_map[s][1]
            for s, ow in owner_of.items()
            if s in store_profit_map
            and ow in team_scores
            and team_scores[ow]["bot_type"] == "spicebot"
            and team_scores[ow]["bot_strategy"] != "naive"
        ]
        sb_revs = [
            float(final_store[(gi, s)]["total_revenue"])
            for s, ow in owner_of.items()
            if ow in team_scores
            and team_scores[ow]["bot_type"] == "spicebot"
            and team_scores[ow]["bot_strategy"] != "naive"
        ]
        mean_prof_sb = (sum(sb_profs) / len(sb_profs)) if sb_profs else mean_prof_all
        mean_rev_sb = (sum(sb_revs) / len(sb_revs)) if sb_revs else mean_rev_all

        for sn in sorted(owner_of.keys()):
            if sn not in static_feats or sn not in store_profit_map:
                continue
            ow = owner_of[sn]
            trow = team_scores.get(ow)
            if trow is None:
                continue
            ar = auc_info.get(sn)
            round_num = ar.round_num if ar else 0
            price_paid = ar.bid if ar else 0
            auction_pos = (float(round_num) / float(total_rounds)) if round_num > 0 else 0.5
            price_paid_frac = float(price_paid) / float(starting_balance)

            # Ex-post and auction-time rival counts in this store's zones
            rival_owners: set[str] = set()
            earlier_rival_owners: set[str] = set()
            same_owner_other = 0
            for z in store_zones.get(sn, []):
                for other_s in z.stores:
                    if other_s == sn:
                        continue
                    o_team = owner_of.get(other_s)
                    if not o_team:
                        continue
                    if o_team == ow:
                        same_owner_other = 1
                    else:
                        rival_owners.add(o_team)
                        o_ar = auc_info.get(other_s)
                        if ar is not None and o_ar is not None and o_ar.round_num < ar.round_num:
                            earlier_rival_owners.add(o_team)

            sup_spend, op_profit = store_profit_map[sn]
            rev = float(final_store[(gi, sn)]["total_revenue"])
            b_ver = (
                hash2name.get(trow["params_hash"])
                or trow["persona"]
                or ("naive" if trow["bot_strategy"] == "naive" else trow["bot_type"])
            )
            is_spicebot_c = int(trow["bot_type"] == "spicebot" and trow["bot_strategy"] != "naive")

            rec: dict[str, Any] = {
                "run_id": run_id,
                "game_uid": f"{run_id}:g{gi}",
                "game_index": gi,
                "map_name": map_spec.name,
                "store_name": sn,
                "owner_team": ow,
                "bot_type": trow["bot_type"],
                "bot_strategy": trow["bot_strategy"],
                "bot_version": b_ver,
                "is_spicebot_c": is_spicebot_c,
                "owner_score": trow["score"],
                "owner_owned_stores": trow["owned_stores"],
                "playing_ticks": playing_ticks,
                "n_teams": n_teams,
                "n_stores": len(map_spec.stores),
                "has_auction_log": int(ar is not None),
                "auction_round": round_num,
                "price_paid": price_paid,
                "units_sold": round(units_sold[(gi, sn)], 2),
                "store_revenue": rev,
                "store_supply_spend": round(sup_spend, 2),
                "store_profit": round(op_profit, 2),
                "target_profit_norm": (op_profit / mean_prof_all) if mean_prof_all > 1.0 else 0.0,
                "target_rev_norm": (rev / mean_rev_all) if mean_rev_all > 1.0 else 0.0,
                "target_profit_sb_norm": (op_profit / mean_prof_sb) if mean_prof_sb > 1.0 else 0.0,
                "target_rev_sb_norm": (rev / mean_rev_sb) if mean_rev_sb > 1.0 else 0.0,
                # Dynamic / auction features (map-relative)
                "auction_pos": auction_pos,
                "price_paid_frac": price_paid_frac,
                "rival_owners_in_zones": float(len(rival_owners)),
                "earlier_rivals_in_zones": float(len(earlier_rival_owners)),
                "same_owner_in_zone": float(same_owner_other),
            }
            rec.update(static_feats[sn])
            rows.append(rec)

    return rows


def extract_team_sum_rows_for_run(
    run_dir: Path,
    maps: dict[str, MapSpec],
    *,
    starting_balance: int = 100000,
) -> list[dict[str, Any]]:
    """Extract team-level rows with exact owned-store feature lists from ANY run with auction logs.

    Used for cross-map / leave-map-out validation across all 5 maps (Default, comp40,
    cheap-sprawl, highprice-scarce, tight-choke), including runs without stores_ticks.csv
    like league2-cmp, night1 (final games), and smoke_map_*.
    """
    scores_by_game = read_completed_scores(run_dir)
    if not scores_by_game:
        return []
    auctions_by_game = parse_server_auctions(run_dir)
    if not auctions_by_game:
        return []

    run_id = run_dir.name
    out: list[dict[str, Any]] = []
    for gi in sorted(scores_by_game.keys()):
        if gi not in auctions_by_game:
            continue
        team_scores = scores_by_game[gi]
        _, rounds = auctions_by_game[gi]
        store_names = {r.store_name for r in rounds if r.store_name}
        map_spec = identify_map(store_names, maps)
        if map_spec is None:
            continue
        playing_ticks = max((r["ticks_logged"] for r in team_scores.values()), default=0)
        if playing_ticks <= 0:
            continue
        n_teams = len(team_scores)
        static_feats = compute_map_store_features(map_spec, n_teams, playing_ticks)
        store_zones = map_spec.store_zones
        total_rounds = max(len(rounds), 1)

        auc_by_store = {r.store_name: r for r in rounds}
        owner_of = {r.store_name: r.winner for r in rounds if r.winner}
        stores_by_team: dict[str, list[str]] = defaultdict(list)
        for sn, ow in owner_of.items():
            stores_by_team[ow].append(sn)

        # Game mean operating profit per store
        tot_profit = 0.0
        tot_rev = 0.0
        tot_owned = 0
        for tname, trow in team_scores.items():
            s_list = stores_by_team.get(tname, [])
            if not s_list:
                continue
            auc_paid = sum(auc_by_store[s].bid for s in s_list)
            tot_profit += float(trow["score"] - starting_balance + auc_paid)
            tot_rev += float(trow["total_revenue"])
            tot_owned += len(s_list)
        if tot_owned == 0:
            continue
        mean_prof_per_store = tot_profit / tot_owned
        mean_rev_per_store = tot_rev / tot_owned

        for tname, trow in team_scores.items():
            s_list = stores_by_team.get(tname, [])
            if not s_list or any(s not in static_feats for s in s_list):
                continue
            auc_paid = sum(auc_by_store[s].bid for s in s_list)
            op_profit = float(trow["score"] - starting_balance + auc_paid)
            store_feat_list: list[dict[str, float]] = []
            for sn in s_list:
                ar = auc_by_store[sn]
                rival_owners = set()
                earlier_rivals = set()
                same_owner = 0
                for z in store_zones.get(sn, []):
                    for other_s in z.stores:
                        if other_s == sn:
                            continue
                        o_team = owner_of.get(other_s)
                        if not o_team:
                            continue
                        if o_team == tname:
                            same_owner = 1
                        else:
                            rival_owners.add(o_team)
                            o_ar = auc_by_store.get(other_s)
                            if o_ar and o_ar.round_num < ar.round_num:
                                earlier_rivals.add(o_team)
                sf = dict(static_feats[sn])
                sf["auction_pos"] = float(ar.round_num) / float(total_rounds)
                sf["price_paid_frac"] = float(ar.bid) / float(starting_balance)
                sf["rival_owners_in_zones"] = float(len(rival_owners))
                sf["earlier_rivals_in_zones"] = float(len(earlier_rivals))
                sf["same_owner_in_zone"] = float(same_owner)
                store_feat_list.append(sf)

            out.append(
                {
                    "run_id": run_id,
                    "game_uid": f"{run_id}:g{gi}",
                    "map_name": map_spec.name,
                    "team_name": tname,
                    "bot_type": trow["bot_type"],
                    "bot_strategy": trow["bot_strategy"],
                    "is_spicebot_c": int(trow["bot_type"] == "spicebot" and trow["bot_strategy"] != "naive"),
                    "owned_stores": len(s_list),
                    "playing_ticks": playing_ticks,
                    "team_op_profit": op_profit,
                    "team_revenue": float(trow["total_revenue"]),
                    "target_team_profit_norm": (op_profit / mean_prof_per_store) if mean_prof_per_store > 1.0 else 0.0,
                    "target_team_rev_norm": (float(trow["total_revenue"]) / mean_rev_per_store) if mean_rev_per_store > 1.0 else 0.0,
                    "store_features": store_feat_list,
                }
            )
    return out
