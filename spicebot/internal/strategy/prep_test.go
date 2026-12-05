package strategy

import (
	"testing"

	"github.com/hackathon/playbot/internal/client"
)

func TestZoneStoreCounts(t *testing.T) {
	m := zoneStoreCounts([]client.WorldZone{{Name: "a", StoreIds: []int64{1, 2, 3}}, {Name: "b"}})
	if m["a"] != 3 {
		t.Errorf("a: got %d, want 3", m["a"])
	}
	if _, ok := m["b"]; ok {
		t.Error("zone without storeIds must fall back to the estimate")
	}
}

func TestEndgameDurEndsAfterT(t *testing.T) {
	if d := endgameDur(20, 500, 100); d != 20 {
		t.Errorf("mid-game: got %d, want 20", d)
	}
	if d := endgameDur(20, 500, 490); d != 11 || 490+int64(d) != 501 {
		t.Errorf("endgame: got %d, want end tick T+1", d)
	}
}

func TestTaperBuffer(t *testing.T) {
	if b := taperBuffer(0.5, 500, 100, 20); b != 0.5 {
		t.Errorf("mid-game: got %v", b)
	}
	if b := taperBuffer(0.5, 500, 498, 20); b != 0 {
		t.Errorf("end: got %v, want 0", b)
	}
	if b := taperBuffer(0.5, 500, 488, 20); b != 0.25 {
		t.Errorf("half: got %v, want 0.25", b)
	}
}
