package learn

import (
	"encoding/json"
	"errors"
	"os"
	"strings"
)

// MarketMemory is what rivals paid for stores in earlier games. Maps differ between
// games, so the price is stored relative to the starting balance and per unit of
// relative store score (1 = an average store on that map).
type MarketMemory struct {
	Games    int     // games this is built from
	Rounds   int     // closed rounds (won by rivals) behind RateFrac
	RateFrac float64 // median price per unit of relative score / starting balance
}

// MarketPath is the market file next to the profiles file: memory.json -> memory-market.json.
func MarketPath(profilesPath string) string {
	return strings.TrimSuffix(profilesPath, ".json") + "-market.json"
}

// LoadMarket reads the market memory; a missing file is an empty memory.
func LoadMarket(path string) (MarketMemory, error) {
	var m MarketMemory
	b, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return m, nil
	}
	if err != nil {
		return m, err
	}
	err = json.Unmarshal(b, &m)
	return m, err
}

// SaveMarket writes the market memory (temp file + rename).
func SaveMarket(path string, m MarketMemory) error {
	b, err := json.MarshalIndent(m, "", "  ")
	if err != nil {
		return err
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, append(b, '\n'), 0o644); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}

// MergeMarket adds one game's observation, weighting every game equally.
func MergeMarket(old MarketMemory, rateFrac float64, rounds int) MarketMemory {
	if rounds <= 0 || rateFrac <= 0 {
		return old
	}
	g := float64(old.Games)
	return MarketMemory{
		Games:    old.Games + 1,
		Rounds:   old.Rounds + rounds,
		RateFrac: (old.RateFrac*g + rateFrac) / (g + 1),
	}
}
