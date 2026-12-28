# Task 29 engineering prediction before running the endpoint comparison

Use only the first turn of each seat on 100123. Compare the F menu with the
same exact ordered prefix plus all reachable MoveTo endpoints from the F+
enumerator. Suppress every other supplement. Keep the action a single submitted
index in both arms. Use the same V planner and zero or two extra plans. Never
pass the board or the other arm to the planner. End on the seat boundary.

From the archived F log, mining and Code of Laws precede an adjacent settler
move. Direct MoveTo and the expanded Move should produce equal material,
observed planner input and fog memory immediately after the move. Logs must
differ. The question is whether the conservative invalidation following the
equivalent one-step expansion costs a useful continuation.

Predictions before the new run

| Seat | Extra | F orders and plans | F with endpoints, orders and plans |
|---|---:|---|---|
| 0 | 0 | 4 / 1, no warrior move | 5 / 1, original warrior move |
| 0 | 2 | 5 / 2, replanned warrior move | 5 / 1, original warrior move |
| 1 | 0 | 4 / 1, no city | 6 / 1, city with empty queue |
| 1 | 2 | 7 / 3, city and Scout | 7 / 2, city and Scout |

The V scorer may invalidate for other reasons. Record unexpected results.
A different move after replanning does not imply a higher win rate. Use this
to isolate the executor cost on a matched prefix, never as promotion evidence.
