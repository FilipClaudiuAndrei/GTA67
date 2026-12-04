package params

import "testing"

func TestPersonaShark(t *testing.T) {
	p := Default()
	if err := p.ApplyPersona("shark"); err != nil {
		t.Fatal(err)
	}
	if p.BidAggression != 2 || p.SnipeFrac != 1 || p.ValueCap != 1 {
		t.Errorf("shark not aggressive/early: %+v", p)
	}
}

func TestPersonaWarriorPricesAtCost(t *testing.T) {
	p := Default()
	if err := p.ApplyPersona("warrior"); err != nil || !p.PriceAtCost {
		t.Errorf("warrior: err=%v PriceAtCost=%v", err, p.PriceAtCost)
	}
}

func TestEveryPersonaApplies(t *testing.T) {
	for _, n := range Personas() {
		p := Default()
		if err := p.ApplyPersona(n); err != nil {
			t.Errorf("%s: %v", n, err)
		}
		if p == Default() {
			t.Errorf("%s changed nothing", n)
		}
	}
}

func TestPersonaEmptyAndUnknown(t *testing.T) {
	p := Default()
	if err := p.ApplyPersona(""); err != nil || p != Default() {
		t.Errorf("empty persona should be a no-op: %v", err)
	}
	if err := p.ApplyPersona("nope"); err == nil {
		t.Error("unknown persona should error")
	}
}
