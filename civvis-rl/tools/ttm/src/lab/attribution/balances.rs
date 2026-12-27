//! Sparse, turn-local balance transitions. A common debit can change the
//! last writer of both balances without causing the funding discrepancy.
use std::collections::BTreeMap;

#[derive(Clone, Default)]
pub(super) struct Balances(BTreeMap<String, BTreeMap<u64, (f64, f64)>>);

impl Balances {
    pub(super) fn record(&mut self, key: &str, step: u64, before: f64, after: f64) {
        if before != after {
            self.0
                .entry(key.to_owned())
                .or_default()
                .entry(step)
                .and_modify(|(_, end)| *end = after)
                .or_insert((before, after));
        }
    }

    // Both trajectories fork from the very same decision. Use observed
    // endpoints instead of adding deltas back into floating-point stocks.
    pub(super) fn source(&self, actual: &Self, key: &str) -> Option<u64> {
        let histories = [self.0.get(key), actual.0.get(key)];
        let steps = histories
            .into_iter()
            .flatten()
            .flat_map(|h| h.keys().copied())
            .collect::<std::collections::BTreeSet<_>>();
        let mut source = None;
        let mut previous = None;
        for step in steps {
            let changes = histories.map(|h| h.and_then(|v| v.get(&step).copied()));
            let prior = previous.unwrap_or_else(|| {
                let common = changes.into_iter().flatten().next().unwrap().0;
                [common; 2]
            });
            let [left, right] = std::array::from_fn(|i| changes[i].unwrap_or((prior[i], prior[i])));
            let [(p0, p1), (a0, a1)] = [left, right];
            if [p0, a0] != prior || !p1.is_finite() || !a1.is_finite() {
                return None;
            }
            source = if p1 == a1 {
                None
            } else if p0 == a0 {
                Some(step)
            } else if p1 - p0 == a1 - a0 {
                source
            } else {
                // More than one intervention shaped the outstanding gap.
                None
            };
            previous = Some([p1, a1]);
        }
        source
    }
}

#[test]
fn shared_debits_preserve_only_a_unique_outstanding_discrepancy() {
    for key in ["gold", "faith", "strategic.iron"] {
        let (mut p, mut a) = (Balances::default(), Balances::default());
        p.record(key, 2, 95., 120.);
        p.record(key, 3, 120., 60.);
        a.record(key, 3, 95., 35.);
        assert_eq!(p.source(&a, key), Some(2));
        assert_eq!(a.source(&p, key), Some(2));
        a.record(key, 4, 35., 40.);
        assert_eq!(p.source(&a, key), None);
        p.record(key, 5, 60., 40.);
        assert_eq!(p.source(&a, key), None);
        a.record(key, 6, 40., 80.);
        assert_eq!(p.source(&a, key), Some(6));
    }
}
