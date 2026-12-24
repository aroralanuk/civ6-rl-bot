"""C6 layout and C9 ownership at the Python boundary."""

import numpy as np
import pytest

from civvis_rl import VecEnv, new_out_buffers


@pytest.mark.parametrize("width,height", [(28, 18), (44, 26)], ids=["28x18", "44x26"])
def test_reset_shapes_and_dtypes(width, height):
    n, p, k = 2, 3, 512
    env = VecEnv({"width": width, "height": height}, n)
    expected = {
        "spatial": (np.float32, (n, 41, height, width)),
        "global": (np.float32, (n, 48)),
        "cand_feats": (np.float32, (n, k, 144)),
        "cand_id": (np.int32, (n, k)),
        "cand_tiles": (np.int32, (n, k, 4)),
        "cand_kind": (np.int16, (n, k)),
        "cand_mask": (np.bool_, (n, k)),
        "cand_count": (np.int32, (n,)),
        "overflow": (np.int32, (n,)),
        "turn": (np.int32, (n,)),
        "seat": (np.int8, (n,)),
        "reward": (np.float32, (n, p)),
        "verdict": (np.int8, (n, p)),
        "terminated": (np.bool_, (n,)),
        "truncated": (np.bool_, (n,)),
        "refused": (np.bool_, (n,)),
        "autoreset": (np.bool_, (n,)),
        "episode": (np.uint64, (n,)),
    }
    spec = env.spec
    assert (spec["players"], spec["k_max"]) == (p, k)
    assert spec["keys"] == expected
    for batch in (env.reset(), new_out_buffers(spec)):
        assert batch.keys() == expected.keys()
        for key, arr in batch.items():
            assert (arr.dtype, arr.shape) == expected[key]
            assert arr.flags.c_contiguous and arr.flags.writeable


def test_C9_fresh_arrays_survive_next_step():
    env = VecEnv(None, 2)
    env.reset()
    actions = np.zeros(2, dtype=np.int64)
    held = env.step(actions)
    copies = {key: arr.copy() for key, arr in held.items()}
    fresh = env.step(actions)
    for key, arr in held.items():
        np.testing.assert_array_equal(arr, copies[key], strict=True)
        assert not np.shares_memory(arr, fresh[key])


@pytest.mark.parametrize("profile", ["domination", "raw"])
def test_C9_out_buffers_written_in_place(profile):
    env, twin = (VecEnv(None, 2, profile=profile) for _ in range(2))
    out = new_out_buffers(env.spec)
    original = out.copy()
    if profile == "raw":
        for key in ("spatial", "global", "cand_feats", "cand_id", "cand_tiles"):
            assert out[key].size == 0
    for op, args in (("reset", ()), ("step", (np.zeros(2, dtype=np.int64),))):
        expected = getattr(twin, op)(*args)
        for key, arr in out.items():
            # Poison even padding and always-zero fields to detect incomplete writes.
            arr[...] = np.logical_not(expected[key])
        actual = getattr(env, op)(*args, out=out)
        assert actual.keys() == original.keys() == expected.keys()
        for key, arr in actual.items():
            assert arr is original[key]
            np.testing.assert_array_equal(arr, expected[key], strict=True)


def test_C9_boolean_storage_prepared_before_rust_borrows():
    env = VecEnv(None, 2)
    out = env.reset()
    flags = [a for a in out.values() if a.dtype == np.bool_]
    previous = [a.copy() for a in flags]
    for a in flags:
        # NumPy bool views can contain bytes that are invalid Rust bools.
        a.view(np.uint8)[a] = 0x55
    # An invalid action stops the simulator before it writes a row, so
    # initialization at the array boundary is observable in isolation.
    before = env.state_hash()
    with pytest.raises(ValueError):
        env.step([-1, 0], out=out)
    np.testing.assert_array_equal(env.state_hash(), before)
    for a, expected in zip(flags, previous, strict=True):
        np.testing.assert_array_equal(a.view(np.uint8), expected.view(np.uint8))
        a.view(np.uint8).fill(0x55)
    env.step([0, 0], out=out)
    for a in flags:
        assert np.all(a.view(np.uint8) <= 1)


def test_C9_disjoint_views_share_one_allocation():
    env = VecEnv(None, 2, profile="raw")
    out = env.reset()
    counts = np.full((2, 2), -1, dtype=np.int32)
    out["turn"], out["overflow"] = counts
    env.step(np.zeros(2, dtype=np.int64), out=out)
    assert counts[0].tolist() == [2, 2]
    assert (counts[1] >= 0).all()


def _invalid_columns():
    shared = np.zeros(2, dtype=np.int32)
    yield pytest.param({"turn": shared, "overflow": shared}, id="alias")
    # Independent base objects over one backing allocation.
    backing = bytearray(12)
    first = np.frombuffer(backing, np.int32, count=2)
    last = np.frombuffer(backing, np.int32, count=2, offset=4)
    yield pytest.param({"turn": first, "overflow": last}, id="partial_alias")
    readonly = np.zeros(2, dtype=np.uint64)
    readonly.flags.writeable = False
    yield pytest.param({"episode": readonly}, id="readonly")
    yield pytest.param({"turn": np.zeros(4, np.int32)[::2]}, id="sliced")
    yield pytest.param({"reward": np.zeros((2, 3), np.float32, order="F")}, id="fortran")
    yield pytest.param({"reward": np.zeros((2, 3), np.float64)}, id="float64")
    yield pytest.param({"turn": shared.view(shared.dtype.newbyteorder())}, id="byteswapped")
    yield pytest.param({"turn": np.frombuffer(bytearray(9), np.int32, offset=1)}, id="misaligned")
    yield pytest.param({"reward": np.zeros((3, 2), np.float32)}, id="wrong_shape")
    yield pytest.param({"turn": [0, 0]}, id="nonarray")
    yield pytest.param({"extra": shared}, id="extra")
    yield pytest.param(None, id="missing")


@pytest.mark.parametrize("updates", list(_invalid_columns()))
def test_out_validation(updates):
    env = VecEnv(None, 2)
    out = new_out_buffers(env.spec)
    if updates is None:
        del out["episode"]
    else:
        out.update(updates)

    env.reset()
    before = env.state_hash().copy()
    with pytest.raises(ValueError):
        env.step(np.zeros(2, dtype=np.int64), out=out)
    np.testing.assert_array_equal(env.state_hash(), before)
    with pytest.raises(ValueError):
        env.reset(out=out)
    np.testing.assert_array_equal(env.state_hash(), before)


def test_invalid_input_arrays():
    env = VecEnv(None, 2)
    env.reset()
    before = env.state_hash().copy()
    for invalid in (
        np.zeros(2, dtype=np.int32),
        np.zeros(2, dtype=np.dtype(np.int64).newbyteorder()),
        np.zeros((2, 1), dtype=np.int64),
        np.zeros(4, dtype=np.int64)[::2],
        np.frombuffer(bytearray(17), np.int64, offset=1),
    ):
        with pytest.raises(ValueError):
            env.step(invalid)
    with pytest.raises(ValueError):
        env.reset(np.array([100000, 100001], dtype=np.int64))
    np.testing.assert_array_equal(env.state_hash(), before)


def test_inputs_must_not_alias_outputs():
    env = VecEnv(None, 2)
    out = new_out_buffers(env.spec)
    env.reset()
    before = env.state_hash().copy()
    episode = out["episode"]
    episode[:] = 0
    with pytest.raises(ValueError):
        env.step(episode.view(np.int64), out=out)
    episode[:] = [100000, 100001]
    with pytest.raises(ValueError):
        env.reset(seeds=episode, out=out)
    episode[:] = [0, 1]
    with pytest.raises(ValueError):
        env.reset(env_ids=episode.view(np.int64), out=out)
    np.testing.assert_array_equal(env.state_hash(), before)


def test_C9_boolean_normalization_is_independent_of_numpy_callbacks(monkeypatch):
    env = VecEnv(None, 1)
    out = env.reset([100001])
    out["cand_mask"].view(np.uint8).fill(0x80)

    def unexpected_callback(*args, **kwargs):
        raise AssertionError("a Python callback cannot guarantee valid Rust bools")

    with monkeypatch.context() as patch:
        patch.setattr(np, "minimum", unexpected_callback)
        with pytest.raises(ValueError) as invalid:
            env.step([-1], out=out)
    assert invalid.value.args[:2] == (0, -1)
    assert (out["cand_mask"].view(np.uint8) == 1).all()
