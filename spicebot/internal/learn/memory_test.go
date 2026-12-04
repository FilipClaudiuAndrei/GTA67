package learn

import (
	"math"
	"os"
	"path/filepath"
	"testing"
)

func TestSaveAndLoadProfilesRoundTrip(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "sub", "profiles.json")

	want := map[string]TeamProfile{
		"Team Alpha": {
			Label:       "shark",
			Games:       2,
			MeanJump:    0.35,
			EarlyFrac:   0.80,
			LateFrac:    0.10,
			PaidVsValue: 1.15,
			StoresWon:   4,
		},
		"Team Beta": {
			Label:       "sniper",
			Games:       1,
			MeanJump:    0.12,
			EarlyFrac:   0.05,
			LateFrac:    0.90,
			PaidVsValue: 0.72,
			StoresWon:   2,
		},
	}

	if err := SaveProfiles(path, want); err != nil {
		t.Fatalf("SaveProfiles failed: %v", err)
	}

	got, err := LoadProfiles(path)
	if err != nil {
		t.Fatalf("LoadProfiles failed: %v", err)
	}
	if len(got) != len(want) {
		t.Fatalf("got %d profiles, want %d", len(got), len(want))
	}
	for name, wp := range want {
		gp, ok := got[name]
		if !ok {
			t.Fatalf("missing profile for %q", name)
		}
		if gp != wp {
			t.Errorf("profile[%q] = %+v, want %+v", name, gp, wp)
		}
	}

	// Ensure atomic save left no temp files behind
	entries, err := os.ReadDir(filepath.Dir(path))
	if err != nil {
		t.Fatalf("ReadDir failed: %v", err)
	}
	if len(entries) != 1 {
		t.Errorf("expected only 1 file in dir after atomic save, found %d", len(entries))
	}
}

func TestLoadProfilesMissingFileReturnsEmptyMap(t *testing.T) {
	path := filepath.Join(t.TempDir(), "does-not-exist.json")
	got, err := LoadProfiles(path)
	if err != nil {
		t.Fatalf("expected nil error for missing file, got %v", err)
	}
	if got == nil || len(got) != 0 {
		t.Fatalf("expected non-nil empty map, got %#v", got)
	}
}

func TestLoadProfilesCorruptFileReturnsError(t *testing.T) {
	path := filepath.Join(t.TempDir(), "corrupt.json")
	if err := os.WriteFile(path, []byte("{not valid json"), 0o644); err != nil {
		t.Fatalf("WriteFile failed: %v", err)
	}
	if _, err := LoadProfiles(path); err == nil {
		t.Fatalf("expected error for corrupt JSON file, got nil")
	}
}

func TestMergeProfilesWeightsAndKeepsUnknownTeams(t *testing.T) {
	old := map[string]TeamProfile{
		"Team Alpha": {
			Label:       "shark",
			Games:       2,
			MeanJump:    0.40,
			EarlyFrac:   0.80,
			LateFrac:    0.10,
			PaidVsValue: 1.00,
			StoresWon:   3,
		},
		"Old Rival": {
			Label:       "value",
			Games:       1,
			MeanJump:    0.05,
			EarlyFrac:   0.10,
			LateFrac:    0.20,
			PaidVsValue: 0.50,
			StoresWon:   1,
		},
		"Zero Cur Games": {
			Label:       "passive",
			Games:       2,
			MeanJump:    0.02,
			EarlyFrac:   0.10,
			LateFrac:    0.10,
			PaidVsValue: 0.30,
			StoresWon:   1,
		},
	}

	cur := map[string]TeamProfile{
		"Team Alpha": {
			Label:       "sniper",
			Games:       1,
			MeanJump:    0.10,
			EarlyFrac:   0.20,
			LateFrac:    0.70,
			PaidVsValue: 0.70,
			StoresWon:   2,
		},
		"New Rival": {
			Label:       "shark",
			Games:       1,
			MeanJump:    0.50,
			EarlyFrac:   0.90,
			LateFrac:    0.05,
			PaidVsValue: 1.20,
			StoresWon:   2,
		},
		"Zero Cur Games": {
			Label:       "shark",
			Games:       0,
			MeanJump:    0.99,
			EarlyFrac:   0.99,
			LateFrac:    0.99,
			PaidVsValue: 0.99,
			StoresWon:   0,
		},
	}

	merged := MergeProfiles(old, cur)

	if len(merged) != 4 {
		t.Fatalf("expected 4 teams in merged map, got %d", len(merged))
	}

	// Team Alpha: weighted 2:1 -> EarlyFrac = 0.60 >= 0.50 -> recomputed label is "shark"
	alpha := merged["Team Alpha"]
	if alpha.Label != "shark" {
		t.Errorf("Alpha label = %q, want shark (from merged EarlyFrac=0.60)", alpha.Label)
	}
	if alpha.Games != 3 || alpha.StoresWon != 5 {
		t.Errorf("Alpha Games=%d StoresWon=%d, want 3 and 5", alpha.Games, alpha.StoresWon)
	}
	almostEq := func(name string, got, want float64) {
		t.Helper()
		if math.Abs(got-want) > 1e-9 {
			t.Errorf("%s = %.6f, want %.6f", name, got, want)
		}
	}
	almostEq("MeanJump", alpha.MeanJump, (2*0.40+1*0.10)/3.0)
	almostEq("EarlyFrac", alpha.EarlyFrac, (2*0.80+1*0.20)/3.0)
	almostEq("LateFrac", alpha.LateFrac, (2*0.10+1*0.70)/3.0)
	almostEq("PaidVsValue", alpha.PaidVsValue, (2*1.00+1*0.70)/3.0)

	// Old Rival kept untouched
	if got := merged["Old Rival"]; got != old["Old Rival"] {
		t.Errorf("Old Rival = %+v, want %+v", got, old["Old Rival"])
	}
	// New Rival added untouched
	if got := merged["New Rival"]; got != cur["New Rival"] {
		t.Errorf("New Rival = %+v, want %+v", got, cur["New Rival"])
	}
	// Zero Cur Games keeps old label and stats when cur.Games == 0
	if got := merged["Zero Cur Games"]; got != old["Zero Cur Games"] {
		t.Errorf("Zero Cur Games = %+v, want %+v", got, old["Zero Cur Games"])
	}
}

func TestMergeProfilesRecomputesUnknownLabel(t *testing.T) {
	old := map[string]TeamProfile{
		"SharkWithUnknownCur": {
			Label:     "shark",
			Games:     1,
			MeanJump:  0.40,
			EarlyFrac: 0.80,
			LateFrac:  0.05,
			StoresWon: 2,
		},
		"SniperMerged": {
			Label:     "unknown",
			Games:     1,
			MeanJump:  0.20,
			EarlyFrac: 0.10,
			LateFrac:  0.80,
			StoresWon: 2,
		},
		"NormalMerged": {
			Label:     "unknown",
			Games:     1,
			MeanJump:  0.15,
			EarlyFrac: 0.30,
			LateFrac:  0.40,
			StoresWon: 1,
		},
		"PassiveTeam": {
			Label:     "passive",
			Games:     1,
			StoresWon: 0,
		},
	}
	cur := map[string]TeamProfile{
		// Team was unobserved in current game (spice.go emits Label="unknown", Games=1, zero stats)
		"SharkWithUnknownCur": {
			Label: "unknown",
			Games: 1,
		},
		// Both games had sniper numbers even though labels were "unknown"
		"SniperMerged": {
			Label:     "unknown",
			Games:     1,
			MeanJump:  0.25,
			EarlyFrac: 0.10,
			LateFrac:  0.70,
			StoresWon: 1,
		},
		// Moderate early & late fractions -> "normal", not "unknown"
		"NormalMerged": {
			Label:     "unknown",
			Games:     1,
			MeanJump:  0.10,
			EarlyFrac: 0.20,
			LateFrac:  0.30,
			StoresWon: 1,
		},
		// Still passive
		"PassiveTeam": {
			Label:     "passive",
			Games:     1,
			StoresWon: 0,
		},
		// Brand-new team with stats but Label="unknown"
		"OnlyCurShark": {
			Label:     "unknown",
			Games:     1,
			MeanJump:  0.50,
			EarlyFrac: 0.90,
			LateFrac:  0.00,
			StoresWon: 2,
		},
	}

	merged := MergeProfiles(old, cur)

	cases := map[string]string{
		"SharkWithUnknownCur": "shark",
		"SniperMerged":        "sniper",
		"NormalMerged":        "normal",
		"PassiveTeam":         "passive",
		"OnlyCurShark":        "shark",
	}
	for team, want := range cases {
		if got := merged[team].Label; got != want {
			t.Errorf("merged[%q].Label = %q, want %q (profile=%+v)", team, got, want, merged[team])
		}
	}
}
