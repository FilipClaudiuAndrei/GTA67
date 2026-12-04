package learn

import (
	"math"
	"math/rand"
	"testing"
)

func TestDemandEstimatorRecoversSyntheticWithNoise(t *testing.T) {
	est := NewDemandEstimator(8)
	const (
		trueD     = 1.5
		trueK     = 3.0
		wholesale = 18.0
		customers = 200
	)
	rng := rand.New(rand.NewSource(42))
	prices := []float64{24, 28, 32, 36, 40, 44, 48, 50, 26, 34, 38, 42, 46, 30, 35, 45}
	for _, p := range prices {
		pool := math.Round(float64(customers) * trueD)
		frac := math.Max(0, 1.0-p/(trueK*wholesale))
		exactSold := math.Round(pool * frac)
		// Apply ±2% noise
		noise := 1.0 + (rng.Float64()*0.04 - 0.02)
		noisySold := int(math.Round(exactSold * noise))
		est.Observe(p, wholesale, customers, noisySold, false)
	}

	d, k, ok := est.Estimate()
	if !ok {
		t.Fatalf("expected ok=true, got false")
	}
	if math.Abs(d-trueD)/trueD > 0.05 {
		t.Errorf("estimated d=%.4f not within 5%% of %.4f", d, trueD)
	}
	if math.Abs(k-trueK)/trueK > 0.05 {
		t.Errorf("estimated k=%.4f not within 5%% of %.4f", k, trueK)
	}
}

func TestDemandEstimatorIgnoresStockedOutAndInvalid(t *testing.T) {
	est := NewDemandEstimator(4)
	const wholesale = 20.0

	// Stocked-out ticks with distorted low sales must be ignored
	for i := 0; i < 10; i++ {
		est.Observe(30+float64(i), wholesale, 100, 5, true)
	}
	// Invalid inputs must be ignored
	est.Observe(0, wholesale, 100, 50, false)
	est.Observe(-10, wholesale, 100, 50, false)
	est.Observe(30, wholesale, 0, 0, false)
	est.Observe(30, wholesale, -5, 10, false)
	est.Observe(30, 0, 100, 50, false)

	if _, _, ok := est.Estimate(); ok {
		t.Fatalf("expected ok=false when only stocked-out and invalid observations were recorded")
	}

	// Now feed 4 clean observations from d=2.0, k=3.0, W=20 (R=60)
	samples := []struct {
		price float64
		sold  int
	}{
		{15, 150}, // 200 * (1 - 15/60) = 150
		{30, 100}, // 200 * (1 - 30/60) = 100
		{45, 50},  // 200 * (1 - 45/60) = 50
		{24, 120}, // 200 * (1 - 24/60) = 120
	}
	for _, s := range samples {
		est.Observe(s.price, wholesale, 100, s.sold, false)
	}

	d, k, ok := est.Estimate()
	if !ok {
		t.Fatalf("expected ok=true after 4 valid points")
	}
	if math.Abs(d-2.0) > 1e-6 || math.Abs(k-3.0) > 1e-6 {
		t.Errorf("expected d=2.0, k=3.0; got d=%.6f, k=%.6f", d, k)
	}
}

func TestDemandEstimatorFewerThanMinObs(t *testing.T) {
	est := NewDemandEstimator(8)
	for i := 0; i < 7; i++ {
		p := 25.0 + float64(i)*3.0
		sold := int(math.Round(150.0 * (1.0 - p/54.0)))
		est.Observe(p, 18.0, 100, sold, false)
	}
	if _, _, ok := est.Estimate(); ok {
		t.Fatalf("expected ok=false with 7 observations when minObs=8")
	}
	est.Observe(46.0, 18.0, 100, int(math.Round(150.0*(1.0-46.0/54.0))), false)
	if _, _, ok := est.Estimate(); !ok {
		t.Fatalf("expected ok=true once 8 observations are reached")
	}
}

func TestDemandEstimatorAllPricesEqual(t *testing.T) {
	est := NewDemandEstimator(5)
	for i := 0; i < 10; i++ {
		est.Observe(40.0, 18.0, 100, 40, false)
	}
	if _, _, ok := est.Estimate(); ok {
		t.Fatalf("expected ok=false when all prices are equal (zero price variance)")
	}
}

func TestDemandEstimatorRejectsNonPositiveFit(t *testing.T) {
	est := NewDemandEstimator(4)
	// Sales increasing with price -> positive slope -> negative k -> ok=false
	est.Observe(20, 18, 100, 10, false)
	est.Observe(30, 18, 100, 20, false)
	est.Observe(40, 18, 100, 30, false)
	est.Observe(50, 18, 100, 40, false)
	if _, _, ok := est.Estimate(); ok {
		t.Fatalf("expected ok=false for positive slope (k <= 0)")
	}
}

func TestDemandEstimatorSlidingWindow60(t *testing.T) {
	est := NewDemandEstimator(8)
	const wholesale = 20.0
	// Feed 60 old observations with d=1.0, k=2.0 (R=40)
	for i := 0; i < 60; i++ {
		p := 10.0 + float64(i%5)*5.0
		sold := int(math.Round(100.0 * (1.0 - p/40.0)))
		est.Observe(p, wholesale, 100, sold, false)
	}
	// Now feed 60 new observations with d=2.0, k=4.0 (R=80); old 60 should be evicted
	for i := 0; i < 60; i++ {
		p := 20.0 + float64(i%5)*10.0
		sold := int(math.Round(200.0 * (1.0 - p/80.0)))
		est.Observe(p, wholesale, 100, sold, false)
	}

	d, k, ok := est.Estimate()
	if !ok {
		t.Fatalf("expected ok=true")
	}
	if math.Abs(d-2.0) > 0.02 || math.Abs(k-4.0) > 0.02 {
		t.Errorf("sliding window did not evict old regime: got d=%.4f, k=%.4f (want 2.0, 4.0)", d, k)
	}
}
