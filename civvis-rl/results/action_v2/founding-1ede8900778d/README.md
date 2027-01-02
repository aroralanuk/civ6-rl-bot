# When does the observed teacher start production in a new city?

## Expected changes in the next executor release

This is a regression forecast on four known three-turn openings. The
input is the [prior engineering release](../replanning-97ee2412ef1b/README.md)
with archive digest `84c162740bbd46356c6a85e6ce62a7f5dee8e417cc3ce43d8eafd5a9d3baba4d`.
The [eight predicted changes](predictions.json) use only those archived
M decisions. They include the actual menu, pre-action hashes, decision
index, old evidence digest and the ledger of the affected proposal.

For the V change at `5758d37`, predict a refresh in 8 of 36 histories.
Each proposed EndTurn had another plan available, an exact FoundCity
earlier in that plan, an empty new queue and four public production
choices. Indexing starts at zero.

| Engineering map and seat | Turn | Decision | Settings with a spare plan |
| --- | ---: | ---: | --- |
| 100123, seat 1 | 1 | 5 | V2 checkpoint and fresh |
| 100139, seat 0 | 2 | 6 | V1 checkpoint, V2 checkpoint and fresh |
| 100139, seat 1 | 1 | 4 | V1 checkpoint, V2 checkpoint and fresh |

Here V1 and V2 denote one and two extra planner calls under the same M
menu. The remaining 28 histories should match after excluding timers
and run identities. For each changed case require identical observations
and choices to that decision, then a declined EndTurn, a fresh plan at
the same menu and a verified disposition for the next order. The new
production item and all later decisions are outcomes. Record them even
when they contradict the hypothesis. Diagnose every additional change,
including any effects of later changes to sighting invalidation.

The forecast uses prior observations and the separate F investigation.
It cannot estimate support on new maps or any playing-strength gain.
Keep acceptance on HOLD until the new release, constructor audit,
independent check and zero-start resume have been reviewed.
