"""Replay the native CIVVIS decisions through the public Python API."""

import json
from pathlib import Path

from civvis_rl import VecEnv


def test_golden_traces_bit_identical():
    traces = sorted((Path(__file__).parents[1] / "golden").glob("*.jsonl"))
    assert len(traces) == 7
    for trace in traces:
        header, *decisions, footer = map(json.loads, trace.read_text().splitlines())
        opponent = header["opponent"].capitalize()
        config = {"seats": ["Learner", opponent, opponent]}
        env = VecEnv(config, 1, profile="raw")
        assert env.manifest["civvis_commit"] == header["civvis_commit"], trace.name
        batch = env.reset(seeds=[header["seed"]])

        for i, decision in enumerate(decisions):
            at = f"{trace.name} decision {i}"
            assert decision["i"] == i and batch["seat"][0] == 0, at
            candidates = map(json.loads, env.candidates_json(0))
            index = next((j for j, a in enumerate(candidates) if a == decision["action"]), None)
            assert index is not None, f"{at} missing {decision['action']}"
            batch = env.step([index])
            assert int(env.state_hash()[0]) == int(decision["hash"], 16), at

        end = footer["end"]
        assert batch["terminated"][0] and not batch["truncated"][0], trace.name
        assert int(env.state_hash()[0]) == int(end["hash"], 16), trace.name
        terminal = env.terminal_info(0)
        for key in ("turn", "winner", "victory_type"):
            assert terminal[key] == end[key], f"{trace.name} final {key}"
