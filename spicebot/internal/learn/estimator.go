package learn

import (
	"math"
	"sync"
)

const demandWindowSize = 60

type demandObs struct {
	price float64
	x     float64 // price / wholesale
	y     float64 // sold / customers
}

// DemandEstimator fits the hidden linear demand constants (d, k) online via
// ordinary least squares over a sliding window of unrationed ticks:
//
//	sold / customers = d - (d / (k * W)) * price = d - (d / k) * (price / W)
type DemandEstimator struct {
	mu     sync.Mutex
	minObs int
	obs    []demandObs
}

// NewDemandEstimator creates a DemandEstimator requiring at least minObs valid
// observations before Estimate returns ok=true.
func NewDemandEstimator(minObs int) *DemandEstimator {
	if minObs < 2 {
		minObs = 2
	}
	return &DemandEstimator{
		minObs: minObs,
		obs:    make([]demandObs, 0, demandWindowSize),
	}
}

// Observe records one tick of sales data. Stocked-out ticks and non-positive
// prices, wholesale values, or customer counts are ignored.
func (e *DemandEstimator) Observe(price, wholesale float64, customers, sold int, stockedOut bool) {
	if stockedOut || customers <= 0 || sold < 0 || price <= 0 || wholesale <= 0 {
		return
	}
	if math.IsNaN(price) || math.IsInf(price, 0) || math.IsNaN(wholesale) || math.IsInf(wholesale, 0) {
		return
	}

	sample := demandObs{
		price: price,
		x:     price / wholesale,
		y:     float64(sold) / float64(customers),
	}

	e.mu.Lock()
	defer e.mu.Unlock()
	if len(e.obs) >= demandWindowSize {
		copy(e.obs, e.obs[1:])
		e.obs[len(e.obs)-1] = sample
	} else {
		e.obs = append(e.obs, sample)
	}
}

// Estimate returns the least-squares estimates of demandPerCustomer (d) and
// demandElasticityK (k). ok is false if fewer than minObs points are available,
// price variance is zero, or the fitted d or k is non-positive.
func (e *DemandEstimator) Estimate() (d, k float64, ok bool) {
	e.mu.Lock()
	defer e.mu.Unlock()

	n := len(e.obs)
	if n < e.minObs || n < 2 {
		return 0, 0, false
	}

	var sumP, sumX, sumY float64
	for _, o := range e.obs {
		sumP += o.price
		sumX += o.x
		sumY += o.y
	}
	nf := float64(n)
	meanP := sumP / nf
	meanX := sumX / nf
	meanY := sumY / nf

	var varP, sxx, sxy float64
	for _, o := range e.obs {
		dp := o.price - meanP
		dx := o.x - meanX
		dy := o.y - meanY
		varP += dp * dp
		sxx += dx * dx
		sxy += dx * dy
	}

	const eps = 1e-12
	if varP <= eps || sxx <= eps {
		return 0, 0, false
	}

	slope := sxy / sxx
	intercept := meanY - slope*meanX

	if math.IsNaN(intercept) || math.IsInf(intercept, 0) || math.IsNaN(slope) || math.IsInf(slope, 0) {
		return 0, 0, false
	}
	if intercept <= 0 || slope >= 0 {
		return 0, 0, false
	}

	d = intercept
	k = -intercept / slope
	if k <= 0 || math.IsNaN(k) || math.IsInf(k, 0) {
		return 0, 0, false
	}
	return d, k, true
}
