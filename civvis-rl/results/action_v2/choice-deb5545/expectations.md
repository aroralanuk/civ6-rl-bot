# Reading the gold experiment

This is a secondary source-based forecast, recorded **during the build, before seeing the new observations**. The [earlier protocol](protocol.md) controls the experiment. Keep these forecasts separate. A miss is informative and does not invalidate a run.

## What to check

- On the six earned-gold views expect Research (Mining), Civic (Code of Laws) and Scout production, in that relative order. Record intervening orders and exceptions.
- Across all 96 V projections expect zero requests for the gold Warrior.
- Through the 280 sample expect no purchase of any kind. At 379 expect at least one plot request. Check 380, 404 and 405 for more plot requests.
- At each of 454, 455 and 800 expect all six histories to request a Settler purchase. Check for additional plot requests.
- At the real decision an additional buy could prevent a singleton EndTurn. One candidate is map 100139 seat 0 after the remote Builder move. Check the last menu, the source of EndTurn and the immediate board. Treat a different number of choices separately from a different sequence of physical orders.

## Why these alternatives

A Warrior costs 80. The [strategic spending rules](../../../../third_party/CIVVIS/src/ai/advanced.rs) can reserve gold before valuing a purchase. Even if that leaves 80 available, the unit must clear valuation and feasibility checks. A [separate spending pass](../../../../third_party/CIVVIS/src/ai/gold_spending.rs) can prefer a Settler or a plot. For a peaceful city, a 125 reserve plus four times a Settler list cost of 80 would put the check at 445. The first sampled balance above that figure is 454. These are source-based possibilities. The stored plan does not expose a log of rejected alternatives or internal scores.

The [opening book](../../../../third_party/CIVVIS/src/ai.rs) can put a Scout ahead of a Warrior when reconnaissance is missing. A fresh teacher does not inherit the scripted Builder choice. A queued unit is distinct from a paid birth.

Judge the requests on the initial view only. In particular, never infer an executed purchase, a specific internal branch or an exact spending threshold from this table.
