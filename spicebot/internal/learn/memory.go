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

// MergeProfiles combines old and current team profiles weighted by Games.
// Label comes from cur when cur.Games > 0; teams present only in old are kept.
func MergeProfiles(old, cur map[string]TeamProfile) map[string]TeamProfile {
	merged := make(map[string]TeamProfile, len(old)+len(cur))
	for team, p := range old {
		merged[team] = p
	}
	for team, c := range cur {
		o, exists := merged[team]
		if !exists {
			merged[team] = c
			continue
		}
		wOld := float64(maxInt(o.Games, 0))
		wCur := float64(maxInt(c.Games, 0))
		wTot := wOld + wCur

		out := TeamProfile{
			Label:     o.Label,
			Games:     o.Games + c.Games,
			StoresWon: o.StoresWon + c.StoresWon,
		}
		if c.Games > 0 {
			out.Label = c.Label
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
