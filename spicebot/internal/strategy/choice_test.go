package strategy

import (
	"testing"

	"github.com/hackathon/playbot/internal/params"
)

func TestStoreFactorAvoidsSharksOnTopStores(t *testing.T) {
	p := params.Default()
	if got := storeFactor(1.5, 2, 2, 20, p); got != p.SharkAvoid {
		t.Errorf("top store with sharks: got %v, want %v", got, p.SharkAvoid)
	}
	if got := storeFactor(1.0, 2, 2, 20, p); got != 1 {
		t.Errorf("mid store with sharks: got %v, want 1", got)
	}
}

func TestStoreFactorPickyEarlyOnWeakStores(t *testing.T) {
	p := params.Default()
	if got := storeFactor(0.6, 0, 2, 20, p); got != p.Picky {
		t.Errorf("weak store early: got %v, want %v", got, p.Picky)
	}
}

func TestStoreFactorNotPickyWhenRoundsRunOut(t *testing.T) {
	p := params.Default()
	if got := storeFactor(0.6, 0, 2, 3, p); got != 1 {
		t.Errorf("weak store, few rounds left: got %v, want 1", got)
	}
}
