"""Estimate the share of a complete operation represented by each isolated replay."""

import json
from pathlib import Path
from statistics import median


RESULTS = Path(__file__).resolve().parent / "results"


def per_call(sample):
    return sample["elapsed_ns"] / sample["operations"]


def projected_costs(blocks, endpoint, hot_counts, alternatives):
    """Pair within blocks before taking medians. Each weight is real calls per request."""
    measurements = {"public_hot_share_pct": []}
    for lane in alternatives:
        measurements[f"{lane}_saving_us"] = []
        measurements[f"{lane}_saving_pct_of_endpoint"] = []
    for block in blocks:

        def cost(lane):
            timings = block["arms"][lane]["timings"]
            return sum(
                count * per_call(timings[name]) for name, count in hot_counts.items()
            )

        base = cost("public")
        endpoint_ns = per_call(block["arms"]["public"]["timings"][endpoint])
        measurements["public_hot_share_pct"].append(100 * base / endpoint_ns)
        for lane in alternatives:
            saving_ns = base - cost(lane)
            measurements[f"{lane}_saving_us"].append(saving_ns / 1000)
            measurements[f"{lane}_saving_pct_of_endpoint"].append(
                100 * saving_ns / endpoint_ns
            )
    return {key: median(values) for key, values in measurements.items()}


def breakdown(notebook, agent):
    estimates = {}
    blocks = notebook["blocks"]
    for name in ("inject", "library"):
        mix = blocks[0]["arms"]["public"]["provenance"][name]
        estimates["nbconvert_" + name] = projected_costs(
            blocks,
            "e2e_" + name,
            {"hot_changed": mix["changed"], "hot_noop": mix["noop"]},
            ("residual", "handwritten"),
        )
    for suffix in ("", "_noop", "_long"):
        estimates["pydantic_ai" + suffix] = projected_costs(
            agent["blocks"],
            "e2e" + suffix,
            {"hot" + suffix: 1},
            ("residual", "handwritten", "native"),
        )

    components = {}
    for shape in ("changed", "noop"):
        probes = [b["arms"]["public"]["diagnostics"][shape] for b in blocks]
        components["nbconvert_" + shape] = {
            key: median(per_call(p[key]) for p in probes) for key in probes[0]
        }
    probes = [
        b["arms"]["public"]["diagnostics"]["fixture_stage_controls"]
        for b in agent["blocks"]
    ]
    components["pydantic_ai_short_changed"] = {
        key: median(per_call(p[key]) for p in probes) for key in probes[0]
    }
    return {
        "projected_from_isolated_calls": estimates,
        "independent_component_ns": components,
    }


if __name__ == "__main__":
    reports = [
        json.loads((RESULTS / f"{app}-windows.json").read_bytes())
        for app in ("nbconvert", "pydantic-ai")
    ]
    print(json.dumps(breakdown(*reports), indent=2))
