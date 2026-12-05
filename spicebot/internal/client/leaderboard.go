package client

import "context"

// GetLeaderboard fetches GET /leaderboard (every participating team's balance).
func (c *Client) GetLeaderboard(ctx context.Context) ([]LeaderboardEntry, error) {
	var out []LeaderboardEntry
	if err := c.get(ctx, "/leaderboard", &out); err != nil {
		return nil, err
	}
	return out, nil
}
