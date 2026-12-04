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
