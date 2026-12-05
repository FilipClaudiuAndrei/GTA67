# Strategy: clod-supply (Claudiu, Codex 1)

**What it does:** smarter buying from suppliers. Only the supply part changes;
auction and pricing stay as in best.json.

- **Code:** `internal/strategy/supply.go` (`orderStock`, `releasedCapacity`,
  `supplierRush`, `rushOffer`, `contractSlots`, `deliveryHeadroom`)
- **Tests:** `internal/strategy/supply_strategy_test.go`
- **Params file:** `params/clod-supply.json` (best.json + Sup* flags on)

## Flags

| Flag | Type | In clod-supply.json | Meaning |
|---|---|---|---|
| SupCreditCancelled | bool | true | count capacity freed by our own successful cancellations as free again |
| SupSplitOrders | bool | true | split one order over several suppliers when one has too little capacity |
| SupContractBudget | 0..1 | 0.8 | use this fraction of the server's contract limits (0 = off) |
| SupRushThreshold | 0..1 | 0.2 | rise in supplier utilisation that counts as a "rush" (0 = off) |
| SupRushPremium | 0..1 | 0.1 | max fraction over list price we offer during a rush |
| SupQuietDuration | 0..1 | 0.6 | fraction of the max contract length used when there is no rush (0 = off) |
| SupProtectShelf | bool | **false** | keep shelf space for deliveries even if nothing sells |

**Known result:** SupProtectShelf = true halved revenue in local tests (it forces
small 3-tick contracts), so keep it off. With it off, combo.json (all flags) placed
2nd at 1.16M in an 8-team test game (1 game only, luck matters).

## Run it

    scripts/run-local-game.sh clod-supply.json best.json combo.json
