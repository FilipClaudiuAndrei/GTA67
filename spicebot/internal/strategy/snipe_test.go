package strategy

import (
	"testing"

	"github.com/hackathon/playbot/internal/params"
)

func TestSnipeWindowScalesWithRound(t *testing.T) {
	p := params.Default()
	p.SnipeFrac = 0.2
	if got := snipeWindow(10_000, 500, p); got != 2000 {
		t.Errorf("10 s round: got %d, want 2000", got)
	}
	if got := snipeWindow(60_000, 500, p); got != 12_000 {
		t.Errorf("60 s round: got %d, want 12000", got)
	}
}

func TestSnipeWindowLeavesRoomForOneBid(t *testing.T) {
	p := params.Default()
	p.SnipeFrac = 0.05
	// 5% of 3 s is 150 ms, too short to bid even once after the cooldown.
	if got := snipeWindow(3000, 500, p); got != 500+p.LastShotMarginMs+100 {
		t.Errorf("short round: got %d, want %d", got, 500+p.LastShotMarginMs+100)
	}
}

func TestSnipeWindowUnknownRoundUsesFloor(t *testing.T) {
	if got := snipeWindow(0, 500, params.Default()); got != 500+params.Default().LastShotMarginMs+100 {
		t.Errorf("unknown round: got %d", got)
	}
}
