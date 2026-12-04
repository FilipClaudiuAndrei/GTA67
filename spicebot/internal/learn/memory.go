package learn

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
)

// TeamProfile stores cross-game auction behaviour statistics for one rival team.
type TeamProfile struct {
	Label       string  // "shark", "sniper", "value", "passive", "unknown"
	Games       int     // games this profile is built from
	MeanJump    float64 // mean raise as a fraction of the previous high bid
	EarlyFrac   float64 // share of bids in the first third of a round
	LateFrac    float64 // share of bids in the last third of a round
	PaidVsValue float64 // mean price paid / our estimate of the store's value
	StoresWon   int
}

// SaveProfiles atomically writes team profiles as JSON to path (temp file + rename).
func SaveProfiles(path string, m map[string]TeamProfile) error {
	if m == nil {
		m = map[string]TeamProfile{}
	}
	data, err := json.MarshalIndent(m, "", "  ")
	if err != nil {
		return err
	}
	data = append(data, '\n')

	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}

	tmp, err := os.CreateTemp(dir, ".profiles-*.tmp")
	if err != nil {
		return err
	}
	tmpPath := tmp.Name()
	cleanup := func() {
		_ = os.Remove(tmpPath)
	}

	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		cleanup()
		return err
	}
	if err := tmp.Sync(); err != nil {
		_ = tmp.Close()
		cleanup()
		return err
	}
	if err := tmp.Close(); err != nil {
		cleanup()
		return err
	}
	if err := os.Rename(tmpPath, path); err != nil {
		cleanup()
		return err
	}
	return nil
}

// LoadProfiles reads team profiles from JSON at path. If the file does not exist,
// it returns an empty map and a nil error. Corrupt JSON returns an error.
func LoadProfiles(path string) (map[string]TeamProfile, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return map[string]TeamProfile{}, nil
		}
		return nil, err
	}
	var profiles map[string]TeamProfile
	if err := json.Unmarshal(data, &profiles); err != nil {
		return nil, err
	}
	if profiles == nil {
		profiles = map[string]TeamProfile{}
	}
	return profiles, nil
}

func hasObservedActivity(p TeamProfile) bool {
	return p.MeanJump > 0 || p.EarlyFrac > 0 || p.LateFrac > 0 || p.PaidVsValue > 0 || p.StoresWon > 0
}

// ClassifyProfile derives a style label from a profile's aggregate statistics,
// using the same thresholds as Profiler.Label.
func ClassifyProfile(p TeamProfile) string {
	if hasObservedActivity(p) {
		return classifyStats(p.EarlyFrac, p.LateFrac)
	}
	if p.Label == "passive" {
		return "passive"
	}
	return "unknown"
}

// MergeProfiles combines old and current team profiles weighted by Games and
// recomputes Label from the merged statistics so merged profiles never stay
// stuck at "unknown". Teams present only in old are kept.
func MergeProfiles(old, cur map[string]TeamProfile) map[string]TeamProfile {
	merged := make(map[string]TeamProfile, len(old)+len(cur))
	for team, p := range old {
		merged[team] = p
	}
	for team, c := range cur {
		o, exists := merged[team]
		if !exists {
			if c.Games > 0 && (c.Label == "" || c.Label == "unknown") {
				c.Label = ClassifyProfile(c)
			}
			merged[team] = c
			continue
		}
		if c.Games <= 0 {
			continue
		}
		// An unobserved team in cur (no bids/wins and unknown label) carries no
		// new information — keep the existing profile intact instead of diluting it.
		if !hasObservedActivity(c) && (c.Label == "" || c.Label == "unknown") {
			continue
		}

		oldIsEmptyUnknown := !hasObservedActivity(o) && (o.Label == "" || o.Label == "unknown")
		wOld := float64(maxInt(o.Games, 0))
		if oldIsEmptyUnknown {
			wOld = 0
		}
		wCur := float64(maxInt(c.Games, 0))
		wTot := wOld + wCur

		out := TeamProfile{
			Games:     o.Games + c.Games,
			StoresWon: o.StoresWon + c.StoresWon,
		}
		if wTot > 0 {
			out.MeanJump = (o.MeanJump*wOld + c.MeanJump*wCur) / wTot
			out.EarlyFrac = (o.EarlyFrac*wOld + c.EarlyFrac*wCur) / wTot
			out.LateFrac = (o.LateFrac*wOld + c.LateFrac*wCur) / wTot
			out.PaidVsValue = (o.PaidVsValue*wOld + c.PaidVsValue*wCur) / wTot
		} else {
			out.MeanJump = o.MeanJump
			out.EarlyFrac = o.EarlyFrac
			out.LateFrac = o.LateFrac
			out.PaidVsValue = o.PaidVsValue
		}
		if hasObservedActivity(out) {
			out.Label = classifyStats(out.EarlyFrac, out.LateFrac)
		} else if c.Label == "passive" || o.Label == "passive" {
			out.Label = "passive"
		} else {
			out.Label = "unknown"
		}
		merged[team] = out
	}
	return merged
}

func maxInt(a, b int) int {
	if a > b {
		return a
	}
	return b
}
