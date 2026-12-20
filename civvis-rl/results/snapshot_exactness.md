# Snapshot exactness (C15)

Micro-Duel with the Domination profile and Basic Free Cities. Seat 0 founds
its capital, then chooses index 0. Fifty train seeds, one snapshot each.
The first difference shows original → restored.

| Comparison | Equal | Rate |
|---|---:|---:|
| C14 gameplay hash immediately after restore | 50/50 | 100% |
| Next eight steps or until done, matching hashes, statuses and menus | 2/50 | 4% |

Continuation starts with the first step after restore. A match over this
window does not guarantee later equality. Serde omits the action log and
restore restarts the AI and judge. Use fork for exact Advanced or Basic
continuation.

| Seed | Opponent | Turn | Immediate board | First continuation difference |
|---:|---|---:|---|---|
| 100200 | Advanced | 1 | equal | equal |
| 100201 | Basic | 1 | equal | equal |
| 100202 | Advanced | 2 | equal | step 1 .cities.len 2 → 1 |
| 100203 | Basic | 2 | equal | step 1 .players[1].explored.len 33 → 34 |
| 100204 | Advanced | 3 | equal | step 3 .players[1].explored.len 63 → 58 |
| 100205 | Basic | 3 | equal | step 4 .cities[1].queue[0].unit "settler" → "warrior" |
| 100206 | Advanced | 4 | equal | step 3 .cities[1].queue[0].unit "settler" → "warrior" |
| 100207 | Basic | 4 | equal | step 3 .cities[1].queue[0].unit "settler" → "warrior" |
| 100208 | Advanced | 5 | equal | step 1 .cities[1].queue[0].unit "settler" → "warrior" |
| 100209 | Basic | 5 | equal | step 4 .cities[1].queue[0].unit "settler" → "warrior" |
| 100210 | Advanced | 6 | equal | step 1 .cities[1].queue[0].unit "settler" → "warrior" |
| 100211 | Basic | 6 | equal | step 2 .cities[1].queue[0].unit "builder" → "warrior" |
| 100212 | Advanced | 7 | equal | step 1 .cities[1].queue[0].unit "settler" → "warrior" |
| 100213 | Basic | 7 | equal | step 2 .cities[1].queue[0].unit "settler" → "warrior" |
| 100214 | Advanced | 8 | equal | step 3 .players[0].counters.historic_moment_awards:MOMENT_PLAYER_MET_ALL_MAJORS missing on one side |
| 100215 | Basic | 8 | equal | step 1 .cities[1].queue[0].unit "settler" → "warrior" |
| 100216 | Advanced | 9 | equal | step 2 .players[1].explored.len 105 → 110 |
| 100217 | Basic | 9 | equal | step 2 .cities[1].queue[0].unit "builder" → "warrior" |
| 100218 | Advanced | 10 | equal | step 1 .players[1].explored.len 80 → 82 |
| 100219 | Basic | 10 | equal | step 2 .unit_move_trails[16].path[1][0] 12 → 11 |
| 100220 | Advanced | 11 | equal | step 1 .cities[1].queue[0].unit "builder" → "warrior" |
| 100221 | Basic | 11 | equal | step 2 .cities[1].queue[0].building missing on one side |
| 100222 | Advanced | 12 | equal | step 1 .unit_move_trails[21].path[1][0] 3 → 4 |
| 100223 | Basic | 12 | equal | step 3 .cities.len 3 → 2 |
| 100224 | Advanced | 13 | equal | step 1 .cities[1].queue[0].unit "galley" → "warrior" |
| 100225 | Basic | 13 | equal | step 1 .cities[1].queue[0].unit "builder" → "warrior" |
| 100226 | Advanced | 14 | equal | step 1 .cities[1].queue[0].unit "trader" → "warrior" |
| 100227 | Basic | 14 | equal | step 1 .unit_move_trails[23].path[1][0] -1 → 0 |
| 100228 | Advanced | 15 | equal | step 1 .cities[1].queue[0].unit "trader" → "warrior" |
| 100229 | Basic | 15 | equal | step 2 .cities[1].queue[0].building missing on one side |
| 100230 | Advanced | 16 | equal | step 2 .cities[1].queue[0].unit "trader" → "warrior" |
| 100231 | Basic | 16 | equal | step 1 .unit_move_trails[30].path[1][0] 10 → 12 |
| 100232 | Advanced | 17 | equal | step 4 .cities[1].queue[0].district missing on one side |
| 100233 | Basic | 17 | equal | step 2 .cities[1].queue[0].unit "settler" → "warrior" |
| 100234 | Advanced | 18 | equal | step 2 .players[1].explored.len 200 → 196 |
| 100235 | Basic | 18 | equal | step 1 .unit_move_trails[40].path[1][0] 11 → 13 |
| 100236 | Advanced | 19 | equal | step 2 .players[1].civic "craftsmanship" → "mysticism" |
| 100237 | Basic | 19 | equal | step 1 .unit_move_trails[42].path[1][0] 18 → 17 |
| 100238 | Advanced | 20 | equal | step 1 .players[0].counters.historic_moment:met_all_majors missing on one side |
| 100239 | Basic | 20 | equal | step 1 .unit_move_trails[42].path[1][1] 11 → 9 |
| 100240 | Advanced | 21 | equal | step 1 .unit_move_trails[43].path.len 2 → 4 |
| 100241 | Basic | 21 | equal | step 5 .cities[1].queue[0].unit "builder" → "warrior" |
| 100242 | Advanced | 22 | equal | step 1 .players[1].explored[1][0] -7 → -6 |
| 100243 | Basic | 22 | equal | step 1 .cities[1].queue[0].unit "slinger" → "warrior" |
| 100244 | Advanced | 23 | equal | step 1 .players[1].explored.len 155 → 150 |
| 100245 | Basic | 23 | equal | step 1 .unit_move_trails[57].path[1][0] 15 → 14 |
| 100246 | Advanced | 24 | equal | step 1 .players[1].explored.len 207 → 209 |
| 100247 | Basic | 24 | equal | step 1 .cities[1].queue[0].building missing on one side |
| 100248 | Advanced | 25 | equal | step 1 .players[1].explored.len 202 → 195 |
| 100249 | Basic | 25 | equal | step 1 .cities[1].queue[0].unit "settler" → "warrior" |
