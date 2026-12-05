package learn

import "github.com/hackathon/playbot/internal/client"

// RivalSignals are estimates from public observations, suitable for JSON memory.
type RivalSignals struct {
	PriceAggressive bool `json:"priceAggressive"`
	StockoutLikely  bool `json:"stockoutLikely"`
	HeavyBuyer      bool `json:"heavyBuyer"`
}

type RivalSheet struct {
	Teams   map[string]RivalSignals `json:"teams"`
	tick    int64
	ratings map[int64]client.StoreStat
	board   map[string]client.LeaderboardEntry
	used    map[int64]int
}

// Observe compares consecutive observations. A capacity change is market-wide;
// a simultaneous cash drop only suggests which team may have bought capacity.
func (s *RivalSheet) Observe(tick int64, ours string, zones []client.ZoneStat, board []client.LeaderboardEntry, suppliers []client.Supplier) {
	if s.Teams != nil && tick <= s.tick {
		return
	}
	*s = s.next(tick, ours, zones, board, suppliers)
}

// next derives the next sheet without mutating earlier observations.
func (s RivalSheet) next(tick int64, ours string, zones []client.ZoneStat, board []client.LeaderboardEntry, suppliers []client.Supplier) RivalSheet {
	adjacent := s.Teams != nil && tick == s.tick+1
	next := RivalSheet{tick: tick, Teams: map[string]RivalSignals{}, ratings: map[int64]client.StoreStat{}, board: map[string]client.LeaderboardEntry{}, used: map[int64]int{}}
	capacityUp := false
	for _, supplier := range suppliers {
		next.used[supplier.Id] = supplier.UsedCapacity
		if prior, ok := s.used[supplier.Id]; ok && supplier.UsedCapacity > prior {
			capacityUp = true
		}
	}
	for _, entry := range board {
		next.board[entry.TeamName] = entry
		if entry.TeamName == "" || entry.TeamName == ours {
			continue
		}
		prev, seen := s.board[entry.TeamName]
		next.Teams[entry.TeamName] = RivalSignals{HeavyBuyer: adjacent && seen && capacityUp && entry.Balance < prev.Balance}
	}
	for _, zone := range zones {
		var ownDelta float64
		ownCount := 0
		for _, st := range zone.Stores {
			next.ratings[st.StoreId] = st
			if prev, ok := s.ratings[st.StoreId]; ok && st.OwnerTeam == ours && prev.OwnerTeam == ours {
				ownDelta += st.Rating - prev.Rating
				ownCount++
			}
		}
		for _, st := range zone.Stores {
			team := st.OwnerTeam
			if team == "" || team == ours {
				continue
			}
			r := next.Teams[team]
			prev, seen := s.ratings[st.StoreId]
			now, have := next.board[team]
			old, had := s.board[team]
			if adjacent && have && had {

				if seen && prev.OwnerTeam == team {
					delta := st.Rating - prev.Rating
					stalled := delta < 0 && now.TotalRevenue == old.TotalRevenue
					r.StockoutLikely = r.StockoutLikely || stalled
					if ownCount > 0 {
						gaining := delta > 0 && delta > ownDelta/float64(ownCount) && now.TotalRevenue > old.TotalRevenue
						r.PriceAggressive = r.PriceAggressive || gaining || (stalled && s.Teams[team].PriceAggressive)
					}
				}
			}
			next.Teams[team] = r
		}
	}
	return next
}
