package params

import (
	"os"
	"path/filepath"
	"testing"
)

func TestDefaultMatchesLegacy(t *testing.T) {
	p := Default()
	checks := map[string][2]float64{
		"BidStep":          {p.BidStep, 0.10},
		"LastShotJump":     {p.LastShotJump, 0.30},
		"LastShotMarginMs": {float64(p.LastShotMarginMs), 400},
		"BudgetCap":        {p.BudgetCap, 0.70},
		"ValueCap":         {p.ValueCap, 0.50},
		"ReserveSafety":    {p.ReserveSafety, 1.2},
		"EarlyPessimism":   {p.EarlyPessimismFrac, 1.0 / 3},
		"AHigh":            {p.AHigh, 1.6},
		"AMid":             {p.AMid, 0.8},
		"ALow":             {p.ALow, 0.3},
		"AHighRel":         {p.AHighRel, 1.2},
		"AMidRel":          {p.AMidRel, 0.9},
		"BEarly":           {p.BEarly, 0.4},
		"BLateFrac":        {p.BLateFrac, 0.5},
		"BSolo":            {p.BSolo, 1.3},
		"CMin":             {p.CMin, 0.4},
		"CMax":             {p.CMax, 1.3},
		"TargetBuffer":     {p.TargetBuffer, 0.5},
		"TargetSmoothing":  {p.TargetSmoothing, 3},
		"MinOrderFrac":     {p.MinOrderFrac, 0.05},
		"Undercut":         {p.Undercut, 0.05},
		"CashForStock":     {p.CashForStock, 0.6},
		"InitDuration":     {float64(p.InitDuration), 5},
		"EndgameTicks":     {float64(p.EndgameTicks), 3},
		"SnipeFrac":        {p.SnipeFrac, 0.5},
		"ChunkQty":         {float64(p.ChunkQty), 50},
		"QueueOverbid":     {p.QueueOverbid, 0},
		"BidAggression":    {p.BidAggression, 1},
	}
	for name, c := range checks {
		if c[0] != c[1] {
			t.Errorf("%s = %v, want %v", name, c[0], c[1])
		}
	}
	if !p.CancelAndRoll {
		t.Error("CancelAndRoll should default to true")
	}
}

func writeJSON(t *testing.T, body string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "p.json")
	if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
	return path
}

func TestLoadOverlay(t *testing.T) {
	p, err := Load(writeJSON(t, `{"BidStep":0.2}`))
	if err != nil {
		t.Fatal(err)
	}
	want := Default()
	want.BidStep = 0.2
	if p != want {
		t.Errorf("overlay changed more than BidStep: %+v", p)
	}
}

func TestLoadRejectsUnknownKey(t *testing.T) {
	if _, err := Load(writeJSON(t, `{"BidStepp":0.2}`)); err == nil {
		t.Error("expected an error for an unknown key")
	}
}

func TestHashStable(t *testing.T) {
	a, b := Default(), Default()
	if a.Hash() != b.Hash() || len(a.Hash()) != 8 {
		t.Errorf("hash not stable or wrong length: %q %q", a.Hash(), b.Hash())
	}
	b.BidStep = 0.11
	if a.Hash() == b.Hash() {
		t.Error("hash should change when a field changes")
	}
}
