package strategy

// Supply and contracts: Codex 1 owns this file (see AGENTS.md).

import (
	"context"
	"log/slog"
	"math"
	"sort"
	"strconv"

	"github.com/hackathon/playbot/internal/client"
	"github.com/hackathon/playbot/internal/params"
)

// GET /game/state does not expose the contract limits. These are the server's
// documented defaults, with headroom set by SupContractBudget.
const (
	defaultTotalContracts = 5000
	defaultLiveContracts  = 256
)

type supplyTick struct {
	cash          float64
	budget        float64 // SupTickBudget: what is left of this tick's stock budget
	storesLeft    int     // SupTickBudget: stores not yet ordered for this tick
	ordered       map[int64]int
	queuedAt      map[int64]bool
	rushing       map[int64]bool
	cancelled     map[int64]bool
	slots         int
	stockout      bool    // SupCashAdapt: a store had an empty shelf this tick
	budgetLimited bool    // SupCashAdapt: an order was cut by the cash budget this tick
	premium       float64 // supplier premium for contested suppliers (SupRushPremium, or adapted)
	allContested  bool    // SupPremiumAdapt: our stuck rate is high, so treat every supplier as contested
}

// orderStock submits this tick's supplier contracts for one store.
func (s *SpiceStrategy) orderStock(ctx context.Context, k storeTick, forecast float64, sups []client.Supplier, supply *supplyTick, submit func(context.Context, client.ContractRequest) error) {
	if k.t >= k.T-2 {
		return // a new contract could not deliver enough before the end
	}
	buf := s.cfg.P.TargetBuffer
	if k.inv == 0 && k.t > 3 {
		supply.stockout = true
	}
	if s.cfg.P.SupBufferAdapt {
		if s.bufMult == nil {
			s.bufMult = map[int64]float64{}
		}
		m := adaptBufMult(s.bufMult[k.st.StoreId], k.inv, k.st.ShelfCapacity, k.t)
		s.bufMult[k.st.StoreId] = m
		buf *= m
	}
	switch s.posMode {
	case 1:
		buf *= 1.2
	case -1:
		buf *= 0.85
	}
	invEnd := math.Max(0, float64(k.inv+k.del1)-forecast)
	target := forecast + (taperBuffer(buf, k.T, k.t, k.e.D)*forecast-invEnd)/s.cfg.P.TargetSmoothing
	target = math.Max(0, math.Min(target, float64(k.st.ShelfCapacity)-invEnd))
	need := int(math.Round(target)) - k.del2
	if need < int(math.Max(3, s.cfg.P.MinOrderFrac*forecast)) {
		return
	}
	dur := endgameDur(k.e.D, k.T, k.t)
	if dur < 3 {
		return
	}
	p := s.cfg.P
	storeBudget := math.Inf(1)
	if p.SupTickBudget {
		storeBudget = tickAllowance(supply.budget, supply.storesLeft)
		supply.storesLeft--
	}
	room := int64(k.st.ShelfCapacity)
	if p.SupProtectShelf {
		room = deliveryHeadroom(k, s.pending, supply.cancelled)
	}
	for need > 0 && supply.slots > 0 {
		qty := minInt(need, p.ChunkQty)
		want := qty
		if p.SupSplitOrders {
			want = 1
		}
		pick := cheapestFree
		if p.SupEffectivePick && p.SupRushPremium > 0 {
			contested := map[int64]bool{}
			for id, v := range supply.rushing {
				contested[id] = contested[id] || v
			}
			for id, v := range supply.queuedAt {
				contested[id] = contested[id] || v
			}
			pick = func(sups []client.Supplier, ordered map[int64]int, want int) *client.Supplier {
				return cheapestEffective(sups, ordered, want, contested, supply.premium)
			}
		}
		sp := pick(sups, supply.ordered, want)
		if p.SupContractBudget > 0 {
			// Bundle a store's demand when possible, while retaining the legacy
			// chunk as a fallback when splitting is disabled.
			if p.SupSplitOrders {
				qty = need
			} else if whole := pick(sups, supply.ordered, need); whole != nil {
				qty, sp = need, whole
			}
		}
		full := sp == nil
		chunkDur := dur
		if full {
			sp = cheapest(sups)
			if sp == nil || (p.QueueOverbid <= 0 && p.SupRushPremium <= 0) {
				break
			}
			qty = minInt(qty, sp.CapacityPerTick)
			qd, ok := queueChunk(true, supply.queuedAt[sp.Id], dur)
			if !ok {
				break
			}
			chunkDur = qd
		}
		claim := 0 // capacity we count as taken at this supplier this tick
		if !full {
			free := sp.CapacityPerTick - sp.UsedCapacity - supply.ordered[sp.Id]
			qty = minInt(qty, shareOfFree(free, p.SupFreeShare))
			if p.SupFreeShare > 0 && p.SupFreeShare < 1 {
				claim = free // one order per supplier per tick: no 1-unit order spam
			}
		}
		contested := supply.rushing[sp.Id] || supply.queuedAt[sp.Id] || supply.allContested
		price := offerPrice(sp.PricePerUnit, full, supply.queuedAt[sp.Id], p)
		if p.SupRushPremium > 0 {
			price = rushOffer(sp.PricePerUnit, s.lastPrice[k.st.StoreId], contested, supply.premium)
			if full && price == sp.PricePerUnit && p.QueueOverbid <= 0 {
				break
			}
		}
		d := chunkDur
		if !contested && p.SupQuietDuration > 0 {
			d = max(3, int(math.Ceil(float64(chunkDur)*p.SupQuietDuration)))
		}
		if contested && p.SupContestedDuration > 0 && chunkDur > 3 {
			d = max(3, int(math.Ceil(float64(chunkDur)*p.SupContestedDuration)))
		}
		if p.SupProtectShelf {
			qty = min(qty, int(room/2))
			if qty <= 0 {
				break
			}
			d = min(d, int(room/int64(qty))+1)
		}
		budget := supply.cash * s.stockShare()
		if p.SupTickBudget {
			budget = math.Min(storeBudget, supply.budget)
		}
		if cost := float64(price) * float64(qty) * float64(d); cost > budget {
			supply.budgetLimited = true
			d = int(budget / (float64(price) * float64(qty)))
			if d < 3 {
				qty = int(budget / (float64(price) * 3))
				d = 3
			}
		}
		if qty <= 0 || d < 3 {
			break
		}
		req := client.ContractRequest{SupplierId: sp.Id, StoreId: k.st.StoreId, QuantityPerTick: qty, OfferedPrice: price, DurationTicks: d}
		if err := submit(ctx, req); err != nil {
			slog.Warn("contracts: submit failed", "supplier", sp.Name, "qty", qty, "dur", d, "err", err)
			if m := durRe.FindStringSubmatch(err.Error()); m != nil {
				s.maxDur, _ = strconv.Atoi(m[1])
			}
			break
		}
		slog.Info("contracts: submitted", "store", k.st.StoreName, "supplier", sp.Name, "qty", qty, "dur", d, "price", price, "queued", full)
		supply.ordered[sp.Id] += max(qty, claim)
		supply.slots--
		if full {
			supply.queuedAt[sp.Id] = true // one deliberately queued contract per supplier
		}
		s.pending = append(s.pending, sub{store: k.st.StoreId, qty: qty, dur: d, tick: k.t})
		cost := float64(price) * float64(qty) * float64(d)
		supply.cash -= cost
		supply.budget -= cost
		storeBudget -= cost
		room -= int64(qty) * int64(d-1)
		s.supplySubmitted++
		need -= qty
	}
}

func cheapestFree(sups []client.Supplier, ordered map[int64]int, want int) *client.Supplier {
	sorted := append([]client.Supplier{}, sups...)
	sort.Slice(sorted, func(i, j int) bool { return sorted[i].PricePerUnit < sorted[j].PricePerUnit })
	for i := range sorted {
		free := sorted[i].CapacityPerTick - sorted[i].UsedCapacity - ordered[sorted[i].Id]
		if free >= want {
			return &sorted[i]
		}
	}
	return nil
}

// cheapestEffective is cheapestFree ranked by the price we would really offer: list,
// or list*(1+premium) where the supplier is contested (rush, or our order got stuck there).
// A slightly dearer supplier with free capacity can beat a cheap one that queues us.
func cheapestEffective(sups []client.Supplier, ordered map[int64]int, want int, contested map[int64]bool, premium float64) *client.Supplier {
	eff := func(sp client.Supplier) float64 {
		if contested[sp.Id] {
			return math.Ceil(float64(sp.PricePerUnit) * (1 + premium))
		}
		return float64(sp.PricePerUnit)
	}
	free := func(sp client.Supplier) int { return sp.CapacityPerTick - sp.UsedCapacity - ordered[sp.Id] }
	sorted := append([]client.Supplier{}, sups...)
	sort.SliceStable(sorted, func(i, j int) bool {
		if ei, ej := eff(sorted[i]), eff(sorted[j]); ei != ej {
			return ei < ej
		}
		return free(sorted[i]) > free(sorted[j])
	})
	for i := range sorted {
		if free(sorted[i]) >= want {
			return &sorted[i]
		}
	}
	return nil
}

// recentlyStuck: suppliers where one of our contracts got stuck QUEUED in the last mem ticks.
func recentlyStuck(stuckAt map[int64]int64, t int64, mem int) map[int64]bool {
	out := map[int64]bool{}
	if mem <= 0 {
		return out
	}
	for id, at := range stuckAt {
		if t-at <= int64(mem) {
			out[id] = true
		}
	}
	return out
}

// withQueued counts queued demand as used capacity: queued contracts activate before
// ours unless we offer more, so that capacity is not really free.
func withQueued(sups []client.Supplier) []client.Supplier {
	out := append([]client.Supplier(nil), sups...)
	for i := range out {
		out[i].UsedCapacity = min(out[i].CapacityPerTick, out[i].UsedCapacity+out[i].QueuedQuantity)
	}
	return out
}

// stuckRate: share of our recent orders that got stuck in a supplier queue.
func stuckRate(stuck, submitted float64) float64 {
	if submitted < 0.5 {
		return 0
	}
	return math.Min(1, stuck/submitted)
}

// adaptPremium is a thermostat on the supplier premium: while more than 15% of our orders
// get stuck (each costs the cancel penalty), raise it 20%; under 5% lower it 10%.
// Bounds: [base/4, max]. cur 0 = start at base.
func adaptPremium(cur, stuckEMA, subEMA, base, maxP float64) float64 {
	if maxP <= 0 {
		maxP = 0.5
	}
	if cur <= 0 {
		cur = base
	}
	switch r := stuckRate(stuckEMA, subEMA); {
	case r > 0.15:
		cur *= 1.2
	case r < 0.05:
		cur *= 0.9
	}
	return math.Max(base/4, math.Min(maxP, cur))
}

// shareOfFree: a queued order activates only if its WHOLE quantity fits, and rivals order
// from the same free capacity in the same tick, so ask for only part of it (at least 1).
func shareOfFree(free int, share float64) int {
	if share <= 0 || share >= 1 {
		return free
	}
	return max(1, min(free, int(float64(free)*share)))
}

// adaptBufMult: per store thermostat on the stock buffer. An empty shelf loses sales
// (raise 15%); a shelf 80% full risks discarded deliveries and idle cash (lower 15%).
func adaptBufMult(m float64, inv, shelf int, t int64) float64 {
	if m <= 0 {
		m = 1
	}
	switch {
	case inv == 0 && t > 3:
		m *= 1.15
	case shelf > 0 && float64(inv) >= 0.8*float64(shelf):
		m *= 0.85
	}
	return math.Max(0.5, math.Min(2.5, m))
}

// adaptCashShare: while cash cuts orders for an empty shelf, prepay more (x1.1, max
// min(0.95, 1.5*base)); otherwise drift back toward base.
func adaptCashShare(cur, base float64, starved bool) float64 {
	if cur <= 0 {
		cur = base
	}
	if starved {
		return math.Min(math.Min(0.95, 1.5*base), cur*1.1)
	}
	return math.Max(base, cur*0.97)
}

// standingMode reads the public leaderboard after the first quarter of the game.
// Goal is a safe top-3 place: +1 (chase) when we are outside the top 3 and below 80% of
// the 3rd score; -1 (safe) when we are top 3 and at least 15% above the 4th; else 0.
func standingMode(lb []client.LeaderboardEntry, me string, t, T int64) int {
	if T <= 0 || t*4 < T || len(lb) < 4 {
		return 0
	}
	sorted := append([]client.LeaderboardEntry(nil), lb...)
	sort.Slice(sorted, func(i, j int) bool { return sorted[i].Score > sorted[j].Score })
	rank := -1
	for i, e := range sorted {
		if e.TeamName == me {
			rank = i
		}
	}
	if rank < 0 {
		return 0
	}
	mine := float64(sorted[rank].Score)
	switch {
	case rank >= 3 && mine < 0.8*float64(sorted[2].Score):
		return 1
	case rank < 3 && mine >= 1.15*float64(sorted[3].Score):
		return -1
	}
	return 0
}

func cheapest(sups []client.Supplier) *client.Supplier {
	if len(sups) == 0 {
		return nil
	}
	best := &sups[0]
	for i := range sups {
		if sups[i].PricePerUnit < best.PricePerUnit {
			best = &sups[i]
		}
	}
	return best
}

// releasedCapacity credits only successful cancellations of active contracts.
func releasedCapacity(sups []client.Supplier, contracts []client.ContractState, cancelled map[int64]bool) []client.Supplier {
	released := map[int64]int{}
	for _, c := range contracts {
		if c.Status == "ACTIVE" && cancelled[c.ContractId] {
			released[c.SupplierId] += c.QuantityPerTick
		}
	}
	out := append([]client.Supplier(nil), sups...)
	for i := range out {
		out[i].UsedCapacity = max(0, out[i].UsedCapacity-released[out[i].Id])
	}
	return out
}

func supplierRush(sups []client.Supplier, previous map[int64]int, threshold float64) (map[int64]bool, map[int64]int) {
	rushing, current := map[int64]bool{}, map[int64]int{}
	for _, sp := range sups {
		current[sp.Id] = sp.UsedCapacity
		if threshold > 0 && sp.CapacityPerTick > 0 {
			delta := float64(sp.UsedCapacity-previous[sp.Id]) / float64(sp.CapacityPerTick)
			rushing[sp.Id] = delta >= threshold
		}
	}
	return rushing, current
}

// The first possible delivery is t+2, so the retail price must cover the
// effective unit cost even at the minimum three-tick contract duration.
func rushOffer(list, retail int64, contested bool, premium float64) int64 {
	if !contested {
		return list
	}
	return max(list, min(int64(math.Ceil(float64(list)*(1+premium))), (retail-1)*2/3))
}

func contractSlots(fraction float64, submitted, live int, ticksLeft int64) int {
	if fraction <= 0 {
		return math.MaxInt
	}
	remaining := int(float64(defaultTotalContracts)*fraction) - submitted
	liveRemaining := int(float64(defaultLiveContracts)*fraction) - live
	perTick := int(math.Ceil(float64(remaining) / float64(max(1, ticksLeft))))
	return max(0, min(remaining, liveRemaining, perTick))
}

// deliveryHeadroom reserves space for the earliest possible remaining
// deliveries, even if none of the inventory sells before they arrive.
func deliveryHeadroom(k storeTick, pending []sub, cancelled map[int64]bool) int64 {
	room := int64(k.st.ShelfCapacity - k.inv)
	for _, c := range k.snap.Contracts {
		if c.StoreId != k.st.StoreId || cancelled[c.ContractId] {
			continue
		}
		switch c.Status {
		case "ACTIVE":
			room -= int64(c.QuantityPerTick) * max(0, min(c.EndTick, k.T)-k.t)
		case "QUEUED":
			room -= int64(c.QuantityPerTick) * max(0, min(c.EndTick, k.T)-k.t-1)
		}
	}
	for _, order := range pending {
		if order.store == k.st.StoreId {
			first := max(k.t+1, order.tick+2)
			last := min(k.T, order.tick+int64(order.dur))
			room -= int64(order.qty) * max(0, last-first+1)
		}
	}
	return max(0, room)
}

// stockReserve estimates the first contract's prepaid cost from the cheapest
// supplier with capacity, including any planned margin above list.
func stockReserve(shelf, duration int, sups []client.Supplier, safety float64) float64 {
	sp := cheapestFree(sups, nil, 1)
	if sp == nil || shelf <= 0 || duration <= 0 {
		return 0
	}
	qty := min(shelf, sp.CapacityPerTick-sp.UsedCapacity)
	return float64(qty) * float64(sp.PricePerUnit) * float64(duration) * safety
}

// offerPrice is the per-unit price we offer a supplier. Queued contracts activate
// highest offer first, so when the supplier is full (or our last order there queued)
// we pay QueueOverbid over list to jump the queue. Never below list.
func offerPrice(list int64, supplierFull, queuedBefore bool, p params.Params) int64 {
	if (!supplierFull && !queuedBefore) || p.QueueOverbid <= 0 {
		return list
	}
	return int64(math.Ceil(float64(list) * (1 + p.QueueOverbid)))
}

// queueChunk: when every supplier is full we may queue one short contract per
// supplier (a stuck one is cancelled after 2 ticks at a penalty, so keep it small).
func queueChunk(full, queuedAlready bool, dur int) (int, bool) {
	if !full {
		return dur, true
	}
	if queuedAlready {
		return 0, false
	}
	return min(dur, 3), true
}

// endgameDur: near the end, end at T+1 so the contract still delivers on tick T and is
// refunded for the undelivered tick (gap 2), instead of expiring at T.
func endgameDur(D int, T, t int64) int {
	if rem := int(T - t + 1); D > rem {
		return rem
	}
	return D
}

// taperBuffer shrinks the stock buffer linearly to 0 over the last D ticks: leftover stock
// is scored at the cheapest supplier price, below what we paid (gap 2).
func taperBuffer(buf float64, T, t int64, D int) float64 {
	if D <= 0 {
		return buf
	}
	return buf * math.Max(0, math.Min(1, float64(T-t-2)/float64(D)))
}

// tickAllowance splits what is left of the tick's stock budget evenly over the stores
// still to order; a store that spends less leaves more for the next one.
func tickAllowance(left float64, storesLeft int) float64 {
	if left <= 0 {
		return 0
	}
	if storesLeft <= 1 {
		return left
	}
	return left / float64(storesLeft)
}

// overflowVictim picks the ACTIVE contract of a store with the most ticks still to
// deliver, when the shelf is at least frac full: deliveries over the shelf are thrown
// away by the server, already paid for, while a cancel refunds part of the rest.
func overflowVictim(cs []client.ContractState, store int64, inv, shelf int, frac float64, t int64, skip map[int64]bool) (int64, bool) {
	if frac <= 0 || shelf <= 0 || float64(inv) < frac*float64(shelf) {
		return 0, false
	}
	var best int64
	bestLeft := int64(2) // keep contracts about to end anyway
	found := false
	for _, c := range cs {
		if c.StoreId != store || c.Status != "ACTIVE" || skip[c.ContractId] {
			continue
		}
		if left := c.EndTick - t; left > bestLeft {
			best, bestLeft, found = c.ContractId, left, true
		}
	}
	return best, found
}
