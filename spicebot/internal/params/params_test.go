package params

import (
	"bytes"
	"encoding/json"
	"log/slog"
	"os"
	"path/filepath"
	"strings"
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

func TestLoadClampsOutOfRangeAndLogsWarning(t *testing.T) {
	var buf bytes.Buffer
	prev := slog.Default()
	slog.SetDefault(slog.New(slog.NewTextHandler(&buf, &slog.HandlerOptions{Level: slog.LevelWarn})))
	defer slog.SetDefault(prev)

	badJSON := `{
		"BidStep": -5.0,
		"LastShotJump": 99.0,
		"LastShotMarginMs": -100,
		"SnipeFrac": 2.5,
		"BudgetCap": 0.0,
		"ValueCap": 10.0,
		"ReserveSafety": -1.0,
		"EarlyPessimismFrac": 5.0,
		"BidAggression": 0.0,
		"ProfileWindow": 0,
		"Undercut": 0.99,
		"TargetBuffer": -2.0,
		"TargetSmoothing": 0,
		"CashForStock": 0.0,
		"InitDuration": 1,
		"EndgameTicks": -3,
		"ChunkQty": -10,
		"QueueOverbid": 5.0,
		"PriceAtCost": true,
		"PriceStep": 1.0,
		"MinPriceMult": -0.5,
		"MinMargin": -0.5,
		"LearnRate": 3.0,
		"CMin": 1.8,
		"CMax": 0.5
	}`

	p, err := Load(writeJSON(t, badJSON))
	if err != nil {
		t.Fatalf("Load returned unexpected error: %v", err)
	}

	if p.BidStep < 0.01 || p.BidStep > 1.0 {
		t.Errorf("BidStep not clamped: %v", p.BidStep)
	}
	if p.LastShotJump > 2.0 {
		t.Errorf("LastShotJump not clamped: %v", p.LastShotJump)
	}
	if p.LastShotMarginMs < 0 {
		t.Errorf("LastShotMarginMs not clamped: %v", p.LastShotMarginMs)
	}
	if p.SnipeFrac < 0 || p.SnipeFrac > 1.0 {
		t.Errorf("SnipeFrac not clamped: %v", p.SnipeFrac)
	}
	if p.BudgetCap < 0.05 || p.BudgetCap > 1.0 {
		t.Errorf("BudgetCap not clamped: %v", p.BudgetCap)
	}
	if p.ValueCap > 2.0 {
		t.Errorf("ValueCap not clamped: %v", p.ValueCap)
	}
	if p.ReserveSafety < 0.5 {
		t.Errorf("ReserveSafety not clamped: %v", p.ReserveSafety)
	}
	if p.EarlyPessimismFrac > 1.0 {
		t.Errorf("EarlyPessimismFrac not clamped: %v", p.EarlyPessimismFrac)
	}
	if p.BidAggression < 0.1 {
		t.Errorf("BidAggression not clamped: %v", p.BidAggression)
	}
	if p.ProfileWindow < 1 {
		t.Errorf("ProfileWindow not clamped: %v", p.ProfileWindow)
	}
	if p.Undercut > 0.5 {
		t.Errorf("Undercut not clamped: %v", p.Undercut)
	}
	if p.TargetBuffer < 0 {
		t.Errorf("TargetBuffer not clamped: %v", p.TargetBuffer)
	}
	if p.TargetSmoothing < 1.0 {
		t.Errorf("TargetSmoothing not clamped: %v", p.TargetSmoothing)
	}
	if p.CashForStock < 0.05 {
		t.Errorf("CashForStock not clamped: %v", p.CashForStock)
	}
	if p.InitDuration < 2 {
		t.Errorf("InitDuration not clamped: %v", p.InitDuration)
	}
	if p.EndgameTicks < 0 {
		t.Errorf("EndgameTicks not clamped: %v", p.EndgameTicks)
	}
	if p.ChunkQty < 1 {
		t.Errorf("ChunkQty not clamped: %v", p.ChunkQty)
	}
	if p.QueueOverbid > 0.5 {
		t.Errorf("QueueOverbid not clamped: %v", p.QueueOverbid)
	}
	if p.PriceAtCost {
		t.Errorf("PriceAtCost should be clamped to false when loaded from file")
	}
	if p.PriceStep > 0.25 {
		t.Errorf("PriceStep not clamped: %v", p.PriceStep)
	}
	if p.MinPriceMult < 0.10 {
		t.Errorf("MinPriceMult not clamped: %v", p.MinPriceMult)
	}
	if p.MinMargin < 0.01 {
		t.Errorf("MinMargin not clamped (allows pricing at/below cost): %v", p.MinMargin)
	}
	if p.LearnRate > 1.0 {
		t.Errorf("LearnRate not clamped: %v", p.LearnRate)
	}
	if p.CMin > p.CMax {
		t.Errorf("CMin (%v) should not exceed CMax (%v)", p.CMin, p.CMax)
	}
	if !strings.Contains(buf.String(), "level=WARN") {
		t.Errorf("expected WARN log when clamping out-of-range params, got: %q", buf.String())
	}
}

func TestLoadDefaultNoClampWarnings(t *testing.T) {
	var buf bytes.Buffer
	prev := slog.Default()
	slog.SetDefault(slog.New(slog.NewTextHandler(&buf, &slog.HandlerOptions{Level: slog.LevelWarn})))
	defer slog.SetDefault(prev)

	def := Default()
	raw, err := json.Marshal(def)
	if err != nil {
		t.Fatal(err)
	}
	got, err := Load(writeJSON(t, string(raw)))
	if err != nil {
		t.Fatalf("Load(Default) failed: %v", err)
	}
	if got != def {
		t.Errorf("Load(Default) altered defaults: got %+v, want %+v", got, def)
	}
	if buf.Len() != 0 {
		t.Errorf("expected no warnings for Default(), got: %s", buf.String())
	}
}
