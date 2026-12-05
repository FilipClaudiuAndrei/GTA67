package params

import "testing"

func TestLoadAuctionV2File(t *testing.T) {
	p, err := Load("../../params/auction-v2.json")
	if err != nil {
		t.Fatal(err)
	}
	if !p.AucTiming || !p.AucMarket || !p.AucRivalBudget || p.AucPollMs != 20 {
		t.Errorf("auction-v2.json flags not loaded: %+v", p)
	}
}
