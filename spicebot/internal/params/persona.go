package params

import "fmt"

// Sparring opponents for local tests (design/sparring-scenarios.md, section 3).
// Never pass --persona in the competition.
var personas = map[string]func(p *Params){
	"shark": func(p *Params) { // bids high from the start of each round
		p.BidAggression, p.SnipeFrac, p.ValueCap, p.BudgetCap = 2, 1, 1, 0.9
	},
	"sniper": func(p *Params) { // bids only at the last moment, with big jumps
		p.SnipeFrac, p.LastShotJump = 0, 0.6
	},
	"hoarder": func(p *Params) { // fills its shelf with long, large contracts, locking supplier capacity
		p.TargetBuffer, p.TargetSmoothing, p.ChunkQty, p.CashForStock, p.CancelAndRoll = 3, 1, 1000, 0.9, false
	},
	"warrior": func(p *Params) { // price war: sells just above cost
		p.PriceAtCost = true
	},
}

// Personas lists the sparring persona names.
func Personas() []string {
	return []string{"shark", "sniper", "hoarder", "warrior"}
}

// ApplyPersona turns p into a sparring opponent. "" leaves p unchanged.
func (p *Params) ApplyPersona(name string) error {
	if name == "" {
		return nil
	}
	f, ok := personas[name]
	if !ok {
		return fmt.Errorf("unknown persona %q (have %v)", name, Personas())
	}
	f(p)
	return nil
}
