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

// orderStock submits this tick's supplier contracts for one store.
func (s *SpiceStrategy) orderStock(ctx context.Context, k storeTick, forecast float64, sups []client.Supplier, ordered map[int64]int, queuedAt map[int64]bool, cash *float64) {
	if k.t >= k.T-2 {
		return // a new contract could not deliver enough before the end
	}
	invEnd := math.Max(0, float64(k.inv+k.del1)-forecast)
	target := forecast + (taperBuffer(s.cfg.P.TargetBuffer, k.T, k.t, k.e.D)*forecast-invEnd)/s.cfg.P.TargetSmoothing
	target = math.Max(0, math.Min(target, float64(k.st.ShelfCapacity)-invEnd))
	need := int(math.Round(target)) - k.del2
	if need < int(math.Max(3, s.cfg.P.MinOrderFrac*forecast)) {
		return
	}
	dur := endgameDur(k.e.D, k.T, k.t)
	if dur < 3 {
		return
	}
	for need > 0 {
		qty := minInt(need, s.cfg.P.ChunkQty)
		sp := cheapestFree(sups, ordered, qty)
		full := sp == nil
		chunkDur := dur
		if full {
			if s.cfg.P.QueueOverbid <= 0 {
				break
			}
			sp = cheapest(sups) // every supplier is full: queue at the cheapest and outbid the queue
			qty = minInt(qty, sp.CapacityPerTick)
			qd, ok := queueChunk(true, queuedAt[sp.Id], dur)
			if !ok {
				break
			}
			chunkDur = qd
		} else {
			qty = minInt(qty, sp.CapacityPerTick-sp.UsedCapacity-ordered[sp.Id])
		}
		price := offerPrice(sp.PricePerUnit, full, queuedAt[sp.Id], s.cfg.P)
		d := chunkDur
		budget := *cash * s.cfg.P.CashForStock
		if cost := float64(price) * float64(qty) * float64(d); cost > budget {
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
		if err := s.client.SubmitContract(ctx, req); err != nil {
			slog.Warn("contracts: submit failed", "supplier", sp.Name, "qty", qty, "dur", d, "err", err)
			if m := durRe.FindStringSubmatch(err.Error()); m != nil {
				s.maxDur, _ = strconv.Atoi(m[1])
			}
			break
		}
		slog.Info("contracts: submitted", "store", k.st.StoreName, "supplier", sp.Name, "qty", qty, "dur", d, "price", price, "queued", full)
		ordered[sp.Id] += qty
		if full {
			queuedAt[sp.Id] = true // one deliberately queued contract per supplier
		}
		s.pending = append(s.pending, sub{store: k.st.StoreId, qty: qty, dur: d, tick: k.t})
		*cash -= float64(price) * float64(qty) * float64(d)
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

func cheapest(sups []client.Supplier) *client.Supplier {
	best := &sups[0]
	for i := range sups {
		if sups[i].PricePerUnit < best.PricePerUnit {
			best = &sups[i]
		}
	}
	return best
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
