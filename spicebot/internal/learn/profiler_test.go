package learn

import "testing"

// bidRounds feeds n rounds starting at round r0 where team bids once at msLeft
// of a 10 s round, raising the previous high by jump.
func bidRounds(p *Profiler, team string, r0, n int64, msLeft int64, jump float64) {
	for r := r0; r < r0+n; r++ {
		p.Bid(team, r, int64(100*(1+jump)), 100, msLeft)
		p.Closed(r, "someone-else")
	}
}

func TestLabelSharkBidsEarly(t *testing.T) {
	p := NewProfiler(5)
	p.Bid("x", 0, 1, 0, 10_000) // teaches the round length
	bidRounds(p, "s", 1, 5, 9000, 0.5)
	if got := p.Label("s", 2); got != "shark" {
		t.Errorf("got %q, want shark", got)
	}
}

func TestLabelSniperBidsLate(t *testing.T) {
	p := NewProfiler(5)
	p.Bid("x", 0, 1, 0, 10_000)
	bidRounds(p, "n", 1, 5, 800, 0.3)
	if got := p.Label("n", 2); got != "sniper" {
		t.Errorf("got %q, want sniper", got)
	}
}

func TestLabelPassiveRarelyBids(t *testing.T) {
	p := NewProfiler(5)
	p.Bid("x", 0, 1, 0, 10_000)
	bidRounds(p, "q", 1, 1, 5000, 0.1)
	for r := int64(2); r <= 6; r++ {
		p.Closed(r, "someone-else")
	}
	if got := p.Label("q", 2); got != "passive" {
		t.Errorf("got %q, want passive", got)
	}
}

func TestLabelFullAfterMaxStores(t *testing.T) {
	p := NewProfiler(5)
	p.Closed(1, "f")
	p.Closed(2, "f")
	if got := p.Label("f", 2); got != "full" {
		t.Errorf("got %q, want full", got)
	}
}

func TestLabelFollowsStyleChange(t *testing.T) {
	p := NewProfiler(5)
	p.Bid("x", 0, 1, 0, 10_000)
	bidRounds(p, "m", 1, 5, 9000, 0.5) // shark for 5 rounds...
	bidRounds(p, "m", 6, 5, 700, 0.3)  // ...then sniper for 5
	if got := p.Label("m", 2); got != "sniper" {
		t.Errorf("got %q, want sniper (window should forget the early rounds)", got)
	}
}

func TestLabelUnknownTeam(t *testing.T) {
	if got := NewProfiler(5).Label("ghost", 2); got != "unknown" {
		t.Errorf("got %q, want unknown", got)
	}
}

// Regression: a shark that won its stores and stopped bidding was saved to memory as "passive".
func TestLabelKeepsStyleAfterTeamStopsBidding(t *testing.T) {
	p := NewProfiler(5)
	p.Bid("x", 0, 1, 0, 10_000)
	for r := int64(1); r <= 2; r++ {
		p.Bid("s", r, 150, 100, 9000)
		p.Closed(r, "s")
	}
	for r := int64(3); r <= 10; r++ {
		p.Closed(r, "")
	}
	if got := p.Label("s", 0); got != "shark" {
		t.Errorf("got %q, want shark", got)
	}
}

// Review finding 1: the round length came only from bids, so late bidders looked early.
func TestSeenTeachesRoundLengthSoLateBiddersAreNotSharks(t *testing.T) {
	p := NewProfiler(5)
	for r := int64(1); r <= 5; r++ {
		p.Seen(10_000) // round-open event, no leader
		p.Bid("t", r, 150, 100, 4000)
		p.Closed(r, "t2")
	}
	if got := p.Label("t", 2); got == "shark" {
		t.Errorf("bids at 40%% of the round labelled shark")
	}
}

// Fix 5a: tiny early bids (e.g. playbot-fixed dropping $1-$2 early in a $12+ or $10k round)
// must not label a team as "shark".
func TestTinyEarlyBidsNotLabelledShark(t *testing.T) {
	t.Run("2s round playbot-fixed vs real shark", func(t *testing.T) {
		p := NewProfiler(5)
		for r := int64(1); r <= 4; r++ {
			p.Seen(2000)
			// Team Eta (playbot-fixed): single tiny early probe ($1 or $2), then stops.
			p.Bid("Team Eta", r, 1, 0, 1800)
			// Team Beta (shark): bids early AND pushes the round to $12.
			p.Bid("Team Beta", r, 3, 1, 1600)
			p.Bid("Team Beta", r, 8, 5, 1100)
			p.Bid("Team Beta", r, 12, 10, 400)
			p.Closed(r, "Team Beta")
		}
		// Leftover round won uncontested at $1 by Team Eta.
		p.Seen(2000)
		p.Bid("Team Eta", 5, 1, 0, 1800)
		p.Closed(5, "Team Eta")

		if got := p.Label("Team Eta", 2); got != "normal" {
			t.Errorf("Team Eta (tiny $1 early probes): got %q, want normal", got)
		}
		if got := p.Label("Team Beta", 0); got != "shark" {
			t.Errorf("Team Beta (real shark): got %q, want shark", got)
		}
		_, etaEarly, _, _ := p.Stats("Team Eta")
		if etaEarly >= 0.5 {
			t.Errorf("Team Eta earlyFrac = %.2f, want < 0.50 so memory won't relabel as shark", etaEarly)
		}
	})

	t.Run("high-value round tiny probes vs real shark", func(t *testing.T) {
		p := NewProfiler(5)
		for r := int64(1); r <= 5; r++ {
			p.Seen(10_000)
			p.Bid("TinyProbe", r, 5, 0, 9500)
			p.Bid("TinyProbe", r, 8, 6, 8800)
			p.Bid("RealShark", r, 4000, 8, 8200)
			p.Bid("Winner", r, 10_000, 4000, 1500)
			p.Closed(r, "Winner")
		}
		if got := p.Label("TinyProbe", 2); got != "normal" {
			t.Errorf("TinyProbe ($5-$8 in $10k rounds): got %q, want normal", got)
		}
		if got := p.Label("RealShark", 2); got != "shark" {
			t.Errorf("RealShark ($4k early in $10k rounds): got %q, want shark", got)
		}
	})

	t.Run("bare $1 opener before any contested round", func(t *testing.T) {
		p := NewProfiler(5)
		p.Seen(10_000)
		p.Bid("OneDollar", 1, 1, 0, 9500)
		if got := p.Label("OneDollar", 2); got == "shark" {
			t.Errorf("bare $1 opener labelled shark")
		}
	})
}

// Fix 5b: sniper cutoff separates our A/B table sniper (0.633-0.667) from
// hoarder (0.579-0.619), warrior (0.333-0.500), and playbot-fixed (0.400-0.600).
func TestABTableSniperVsHoarderSeparation(t *testing.T) {
	// Exact numbers from our 3-game A/B table in antigravity-night.md (Section 4).
	cases := []struct {
		name string
		prof TeamProfile
		want string
	}{
		{"Team Beta (shark G1)", TeamProfile{Games: 1, EarlyFrac: 1.00, LateFrac: 0.50, MeanJump: 0.54, StoresWon: 2}, "shark"},
		{"Team Beta (shark G2)", TeamProfile{Games: 2, EarlyFrac: 1.00, LateFrac: 0.36, MeanJump: 0.61, StoresWon: 4}, "shark"},
		{"Team Beta (shark G3)", TeamProfile{Games: 3, EarlyFrac: 1.00, LateFrac: 0.31, MeanJump: 0.63, StoresWon: 6}, "shark"},
		{"Team Gamma (sniper G1)", TeamProfile{Games: 1, EarlyFrac: 0.00, LateFrac: 0.667, MeanJump: 0.72, StoresWon: 2}, "sniper"},
		{"Team Gamma (sniper G2)", TeamProfile{Games: 2, EarlyFrac: 0.00, LateFrac: 0.633, MeanJump: 0.65, StoresWon: 4}, "sniper"},
		{"Team Gamma (sniper G3)", TeamProfile{Games: 3, EarlyFrac: 0.00, LateFrac: 0.644, MeanJump: 0.65, StoresWon: 6}, "sniper"},
		{"Team Delta (hoarder G2)", TeamProfile{Games: 2, EarlyFrac: 0.00, LateFrac: 0.619, MeanJump: 0.54, StoresWon: 4}, "normal"},
		{"Team Delta (hoarder G3)", TeamProfile{Games: 3, EarlyFrac: 0.00, LateFrac: 0.579, MeanJump: 0.58, StoresWon: 6}, "normal"},
		{"Team Epsilon (warrior G1)", TeamProfile{Games: 1, EarlyFrac: 0.00, LateFrac: 0.333, MeanJump: 0.65, StoresWon: 2}, "normal"},
		{"Team Epsilon (warrior G2)", TeamProfile{Games: 2, EarlyFrac: 0.00, LateFrac: 0.500, MeanJump: 0.72, StoresWon: 4}, "normal"},
		{"Team Epsilon (warrior G3)", TeamProfile{Games: 3, EarlyFrac: 0.00, LateFrac: 0.500, MeanJump: 0.64, StoresWon: 6}, "normal"},
		{"Team Theta (playbot G2)", TeamProfile{Games: 2, EarlyFrac: 0.30, LateFrac: 0.600, MeanJump: 0.53, StoresWon: 2}, "normal"},
		{"Team Theta (playbot G3)", TeamProfile{Games: 3, EarlyFrac: 0.33, LateFrac: 0.400, MeanJump: 0.58, StoresWon: 3}, "normal"},
		{"Team Zeta (playbot G3)", TeamProfile{Games: 3, EarlyFrac: 0.47, LateFrac: 0.133, MeanJump: 0.72, StoresWon: 3}, "normal"},
	}
	for _, tc := range cases {
		if got := ClassifyProfile(tc.prof); got != tc.want {
			t.Errorf("%s: ClassifyProfile = %q, want %q (Early=%.3f Late=%.3f)",
				tc.name, got, tc.want, tc.prof.EarlyFrac, tc.prof.LateFrac)
		}
	}

	// Live Profiler on 2s rounds: 2/3 late bids (0.667) -> sniper; 3/5 late bids (0.600) -> normal.
	p := NewProfiler(5)
	for r := int64(1); r <= 3; r++ {
		p.Seen(2000)
		// Gamma (sniper): 1 mid bid + 2 late bids across 3 rounds (lateFrac = 2/3 = 0.667).
		if r == 1 {
			p.Bid("Team Gamma", r, 120, 100, 800) // frac=0.40 (not early, not late)
		} else {
			p.Bid("Team Gamma", r, 180, 100, 300) // frac=0.15 (late)
		}
		p.Closed(r, "someone")
	}
	if got := p.Label("Team Gamma", 2); got != "sniper" {
		t.Errorf("live Team Gamma (LateFrac=0.667): got %q, want sniper", got)
	}

	for r := int64(4); r <= 8; r++ {
		p.Seen(2000)
		// Delta (hoarder): 2 mid bids + 3 late bids across 5 rounds (lateFrac = 3/5 = 0.600).
		if r <= 5 {
			p.Bid("Team Delta", r, 120, 100, 800) // frac=0.40
		} else {
			p.Bid("Team Delta", r, 160, 100, 300) // frac=0.15
		}
		p.Closed(r, "someone")
	}
	if got := p.Label("Team Delta", 2); got != "normal" {
		t.Errorf("live Team Delta (LateFrac=0.600): got %q, want normal", got)
	}
}
