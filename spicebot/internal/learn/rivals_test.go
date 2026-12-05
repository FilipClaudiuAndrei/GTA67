package learn

import (
	"github.com/hackathon/playbot/internal/client"
	"testing"
)

func TestRivalSignalsRequireConsecutivePublicEvidence(t *testing.T) {
	var sheet RivalSheet
	zones := []client.ZoneStat{{Stores: []client.StoreStat{{StoreId: 1, OwnerTeam: "us", Rating: 3}, {StoreId: 2, OwnerTeam: "r", Rating: 3}}}}
	board := []client.LeaderboardEntry{{TeamName: "r", Balance: 100, TotalRevenue: 10}}
	suppliers := []client.Supplier{{Id: 1, UsedCapacity: 2}}
	sheet.Observe(1, "us", zones, board, suppliers)
	zones[0].Stores[1].Rating = 3.1
	board[0].Balance = 75
	board[0].TotalRevenue = 15
	suppliers[0].UsedCapacity = 5
	sheet.Observe(2, "us", zones, board, suppliers)
	r := sheet.Teams["r"]
	if !r.PriceAggressive || !r.HeavyBuyer || r.StockoutLikely {
		t.Fatal(r)
	}
	zones[0].Stores[1].Rating = 3
	sheet.Observe(3, "us", zones, board, suppliers)
	if !sheet.Teams["r"].StockoutLikely || !sheet.Teams["r"].PriceAggressive {
		t.Fatal(sheet.Teams)
	}
	sheet.Observe(5, "us", zones, board, suppliers)
	if sheet.Teams["r"].StockoutLikely {
		t.Fatal("stale signal after gap")
	}
}

func TestNextSheetKeepsEarlierObservations(t *testing.T) {
	var sheet RivalSheet
	board := []client.LeaderboardEntry{{TeamName: "r", Balance: 100}}
	suppliers := []client.Supplier{{Id: 4, UsedCapacity: 2}}
	sheet = sheet.next(1, "us", nil, board, suppliers)
	board[0].Balance = 30
	suppliers[0].UsedCapacity = 20
	next := sheet.next(2, "us", nil, board, suppliers)
	if !next.Teams["r"].HeavyBuyer || sheet.Teams["r"].HeavyBuyer || sheet.used[4] != 2 {
		t.Fatal(sheet, next)
	}
}
