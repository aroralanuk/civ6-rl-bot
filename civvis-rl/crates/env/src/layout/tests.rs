use super::*;

#[test]
fn layout_split_rows_disjoint_and_complete() {
    let mut spec = BatchSpec {
        num_envs: 3,
        players: 2,
        k_max: 3,
        obs: ObsSpec {
            planes: 2,
            height: 3,
            width: 4,
            global: 5,
            feat_dim: 6,
            cand_vocab_size: 7,
        },
    };
    let mut buf = BatchBuffers::new(&spec);
    let rows = split_rows(buf.as_mut(), &spec).unwrap();
    assert_eq!(rows.len(), 3);
    for (i, r) in rows.into_iter().enumerate() {
        let n = i as i32 + 1;
        r.obs.spatial.fill(n as f32);
        r.obs.global.fill(n as f32);
        r.obs.cand_feats.fill(n as f32);
        r.obs.cand_id.fill(n);
        r.obs.cand_tiles.fill(n);
        r.cand_kind.fill(n as i16);
        r.cand_mask.fill(i != 1);
        *r.cand_count = n;
        *r.overflow = n + 1;
        *r.turn = n + 2;
        *r.seat = n as i8;
        r.reward.fill(n as f32);
        r.verdict.fill(n as i8);
        *r.terminated = i == 1;
        *r.truncated = i == 2;
        *r.refused = i == 0;
        *r.autoreset = i != 1;
        *r.episode = n as u64;
    }
    fn blocks<T: Copy>(values: [T; 3], width: usize) -> Vec<T> {
        values
            .into_iter()
            .flat_map(|v| std::iter::repeat_n(v, width))
            .collect()
    }
    assert_eq!(buf.spatial, blocks([1., 2., 3.], 24));
    assert_eq!(buf.global, blocks([1., 2., 3.], 5));
    assert_eq!(buf.cand_feats, blocks([1., 2., 3.], 18));
    assert_eq!(buf.cand_id, blocks([1, 2, 3], 3));
    assert_eq!(buf.cand_tiles, blocks([1, 2, 3], 12));
    assert_eq!(buf.cand_kind, blocks([1, 2, 3], 3));
    assert_eq!(buf.cand_mask, blocks([true, false, true], 3));
    assert_eq!(buf.cand_count, [1, 2, 3]);
    assert_eq!(buf.overflow, [2, 3, 4]);
    assert_eq!(buf.turn, [3, 4, 5]);
    assert_eq!(buf.seat, [1, 2, 3]);
    assert_eq!(buf.reward, blocks([1., 2., 3.], 2));
    assert_eq!(buf.verdict, blocks([1, 2, 3], 2));
    assert_eq!(buf.terminated, [false, true, false]);
    assert_eq!(buf.truncated, [false, false, true]);
    assert_eq!(buf.refused, [true, false, false]);
    assert_eq!(buf.autoreset, [true, false, true]);
    assert_eq!(buf.episode, [1, 2, 3]);
    buf.cand_tiles.pop();
    assert!(matches!(
        split_rows(buf.as_mut(), &spec),
        Err(LayoutError::Length {
            field: "cand_tiles",
            expected: 36,
            actual: 35
        })
    ));
    spec.obs.width = usize::MAX;
    assert!(matches!(
        split_rows(buf.as_mut(), &spec),
        Err(LayoutError::Overflow { .. })
    ));
}

#[test]
fn raw_rows_keep_disjoint_masks_without_payloads() {
    let spec = BatchSpec {
        num_envs: 2,
        players: 3,
        k_max: 2,
        obs: ObsSpec::default(),
    };
    let mut batch = BatchBuffers::new(&spec);
    let mut rows = split_rows(batch.as_mut(), &spec).unwrap();
    for row in &rows {
        assert!(row.obs.spatial.is_empty());
        assert!(row.obs.cand_id.is_empty());
        assert!(row.obs.cand_tiles.is_empty());
    }
    rows[1].cand_mask.fill(true);
    assert_eq!(batch.cand_mask, [false, false, true, true]);
}
