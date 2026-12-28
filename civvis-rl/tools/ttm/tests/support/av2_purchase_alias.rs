//! Counterfactual representation check only. No action gets added to an Env.
//! Compare different public orders at the same decision using the V1 encoder.
use civvis::action_space::kind_index;
use civvis::game::{Action, ActionFamilies, Game};
use civvis::name::Name;
use civvis_domination::encoder::DominationEncoder;
use civvis_env::env::Env;
use civvis_env::layout::{BatchBuffers, BatchSpec, ObsRowMut};
use civvis_env::plugin::{DecisionCtx, Encoder};
use civvis_ttm::lab::protocol::sha256;
use serde_json::json;

fn encode(ctx: &DecisionCtx<'_>, menu: &[Action]) -> BatchBuffers {
    let k = ctx.cfg.k_max;
    assert!(menu.len() <= k);
    let mut row = BatchBuffers::new(&BatchSpec {
        num_envs: 1,
        players: ctx.cfg.players,
        k_max: k,
        obs: DominationEncoder.spec(ctx.cfg),
    });
    // Same kind and padding conventions as vec/slot.rs::RowMut::write.
    row.cand_mask[..menu.len()].fill(true);
    row.cand_kind.fill(-1);
    for (out, a) in row.cand_kind.iter_mut().zip(menu) {
        *out = kind_index(a) as i16;
    }
    DominationEncoder.encode(
        ctx,
        menu,
        ObsRowMut {
            spatial: &mut row.spatial,
            global: &mut row.global,
            cand_feats: &mut row.cand_feats,
            cand_id: &mut row.cand_id,
            cand_tiles: &mut row.cand_tiles,
        },
    );
    row
}

// Include padding and compare float bits, including the sign of zero.
fn tensors(row: &BatchBuffers) -> Vec<u8> {
    let mut bytes = vec![];
    for &x in row.spatial.iter().chain(&row.global).chain(&row.cand_feats) {
        assert!(x.is_finite());
        bytes.extend(x.to_le_bytes());
    }
    for &x in row.cand_id.iter().chain(&row.cand_tiles) {
        bytes.extend(x.to_le_bytes());
    }
    for &x in &row.cand_kind {
        bytes.extend(x.to_le_bytes());
    }
    bytes.extend(row.cand_mask.iter().copied().map(u8::from));
    bytes
}

// Check the seven public inputs at the exact purchase boundary. Erasing
// just the appended candidate must recover even the original padding.
pub(super) fn appended_inputs(stock: &Env, expanded: &Env) -> [String; 2] {
    let read = |env: &Env| {
        let ctx = env.decision().unwrap();
        let public = ctx.view.unwrap();
        encode(
            &DecisionCtx {
                game: public,
                ..ctx
            },
            env.candidates(),
        )
    };
    let original = read(stock);
    let mut row = read(expanded);
    let hashes = [sha256(&tensors(&original)), sha256(&tensors(&row))];
    let n = stock.candidates().len();
    assert!(!original.cand_mask[n] && row.cand_mask[n]);
    row.cand_mask[n] = original.cand_mask[n];
    row.cand_kind[n] = original.cand_kind[n];
    row.cand_id[n] = original.cand_id[n];
    let k = row.cand_mask.len();
    let features = row.cand_feats.len() / k;
    let tiles = row.cand_tiles.len() / k;
    let f = n * features..(n + 1) * features;
    let t = n * tiles..(n + 1) * tiles;
    row.cand_feats[f.clone()].copy_from_slice(&original.cand_feats[f]);
    row.cand_tiles[t.clone()].copy_from_slice(&original.cand_tiles[t]);
    assert_eq!(sha256(&tensors(&row)), hashes[0]);
    assert_ne!(hashes[0], hashes[1]);
    hashes
}

// The authoritative clone is consulted only after both menus were encoded.
fn verify_effect(game: &Game, seat: usize, order: &Action, price: f64) {
    let Action::Buy { city, unit, .. } = order else {
        unreachable!()
    };
    let mut copy = game.clone();
    copy.apply(seat, order).unwrap();
    assert!((game.players[seat].gold - copy.players[seat].gold - price).abs() < 1e-8);
    let mut births = copy
        .units
        .iter()
        .filter(|(id, _)| !game.units.contains_key(id));
    let (_, born) = births.next().unwrap();
    assert!(births.next().is_none());
    assert_eq!(
        (born.owner, born.kind, born.pos),
        (seat, *unit, game.cities[city].pos)
    );
}

pub(super) fn check(stock: &Env, warrior: &Action, seed: u64, branch: &str) {
    let pending = stock.decision().unwrap();
    let public = pending.view.unwrap();
    let seat = pending.seat;
    let ctx = DecisionCtx {
        game: public,
        ..pending
    };
    let Action::Buy { city, unit, .. } = *warrior else {
        unreachable!()
    };
    assert_eq!(unit, "warrior");
    let scout = Action::Buy {
        city,
        unit: Name::new("scout"),
        formation: 0,
        currency: "gold".into(),
    };
    let offers = public.legal_actions_within(seat, ActionFamilies::PURCHASES);
    let prices = [warrior, &scout].map(|a| {
        assert!(offers.contains(a) && !ctx.turn.refused.contains(a));
        assert!(!stock.candidates().contains(a));
        public.purchase_quote(seat, a).unwrap()
    });
    let mut menu = stock.candidates().to_vec();
    let at = menu.len();
    menu.extend([warrior.clone(), scout.clone()]);
    let row = encode(&ctx, &menu);
    let original = tensors(&row);
    menu.swap(at, at + 1);
    let swapped = tensors(&encode(&ctx, &menu));
    assert_eq!(&row.cand_id[at..at + 2], &[0, 0]);
    assert!(original == swapped, "purchase order is distinguishable");

    // Positive control. The same two unit types already have distinct
    // production IDs. Swapping their real production rows must change input.
    let [a, b] = ["warrior", "scout"].map(|kind| {
        stock
            .candidates()
            .iter()
            .position(|v| *v == super::super::produce(city, kind))
            .unwrap()
    });
    assert_ne!(row.cand_id[a], row.cand_id[b]);
    menu.swap(at, at + 1);
    menu.swap(a, b);
    let production_swap = tensors(&encode(&ctx, &menu));
    assert!(production_swap != original);

    assert_ne!(prices[0], prices[1]);
    verify_effect(stock.game(), seat, warrior, prices[0]);
    verify_effect(stock.game(), seat, &scout, prices[1]);
    // Optional export of the exact seven public tensors for ProbePolicy.
    // Keep the witness (including map, actor and price) out of those bytes.
    if std::env::var("AV2_BUY_ROW_BYTES").as_deref() == Ok("1") {
        eprintln!(
            "av2_buy_inputs {}",
            serde_json::to_string(&original).unwrap()
        );
    }
    eprintln!(
        "av2_buy_rows {}",
        json!({
            "seed":seed, "seat":seat, "branch":branch, "turn":ctx.turn.turn, "city":city,
            "orders":[warrior, &scout], "indices":[at, at + 1], "quotes":prices,
            "production_indices":[a,b], "production_ids":[row.cand_id[a], row.cand_id[b]],
            "original":sha256(&original), "purchase_swap":sha256(&swapped),
            "production_swap":sha256(&production_swap)
        })
    );
}
