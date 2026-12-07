import argparse
import json
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt


def load_runs(path: Path) -> list[dict[str, Any]]:
    files = [path] if path.is_file() else sorted(path.glob("locust-*.json"))
    if not files:
        raise ValueError(f"No Locust benchmark JSON files found in {path}")

    runs = []
    for file_path in files:
        with file_path.open(encoding="utf-8") as file:
            run = json.load(file)
        if not isinstance(run, dict):
            raise TypeError(f"Benchmark result must be an object in {file_path}")
        if run.get("schema_version") != 1:
            raise ValueError(f"Unsupported benchmark result schema in {file_path}")
        if not isinstance(run.get("engine"), str) or not isinstance(
            run.get("concurrency"), int
        ):
            raise TypeError(f"Engine and concurrency must be typed in {file_path}")
        for field in ("ttft_ms", "itl_ms", "tpot_ms", "requests", "output_tokens"):
            if not isinstance(run.get(field), dict):
                raise TypeError(f"{field} measurements must be objects in {file_path}")
        runs.append(run)
    return runs


def detect_knee(
    runs: list[dict[str, Any]], latency_factor: float = 1.5
) -> dict[str, dict[str, Any] | None]:
    knees: dict[str, dict[str, Any] | None] = {}
    for engine in sorted({run["engine"] for run in runs}):
        engine_runs = sorted(
            (run for run in runs if run["engine"] == engine),
            key=lambda run: run["concurrency"],
        )
        previous_p95 = None
        knee = None
        for run in engine_runs:
            current_p95 = run["ttft_ms"].get("p95")
            cache_peak = run.get("kv_cache_peak")
            reasons = []
            if (
                isinstance(cache_peak, (int, float))
                and cache_peak >= 0.90
            ):
                reasons.append("KV-cache >= 90%")
            if (
                isinstance(current_p95, (int, float))
                and isinstance(previous_p95, (int, float))
                and previous_p95 > 0
                and current_p95 >= previous_p95 * latency_factor
            ):
                reasons.append(
                    f"p95 TTFT increased >= {latency_factor:g}x"
                )
            if reasons:
                knee = {
                    "concurrency": run["concurrency"],
                    "reasons": reasons,
                }
                break
            if isinstance(current_p95, (int, float)):
                previous_p95 = current_p95
        knees[engine] = knee
    return knees


def _fmt(value: Any, decimals: int = 2) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, (int, float)):
        return f"{value:.{decimals}f}"
    return str(value)


def write_markdown(
    runs: list[dict[str, Any]],
    knees: dict[str, dict[str, Any] | None],
    path: Path,
    latency_factor: float,
) -> None:
    lines = [
        "# OmniServe Load Test Results",
        "",
        (
            f"Concurrency knee rule: first load where KV-cache reaches 90% or p95 "
            f"TTFT rises by at least {latency_factor:g}x from the previous load."
        ),
        "",
        "## Concurrency Knee",
        "",
    ]
    for engine, knee in knees.items():
        if knee is None:
            lines.append(f"- **{engine}:** not observed in the measured range.")
        else:
            lines.append(
                f"- **{engine}:** {knee['concurrency']} users "
                f"({'; '.join(knee['reasons'])})."
            )
    lines.extend(
        [
            "",
            "## Measurements",
            "",
            (
                "| Engine | Users | TTFT P50 (ms) | TTFT P95 (ms) | TTFT P99 (ms) "
                "| ITL P50 (ms) | ITL P95 (ms) | TPOT P50 (ms/token) "
                "| TPOT P95 (ms/token) | Output tok/s | Requests/s "
                "| Success % | Error % | KV-cache peak (%) |"
            ),
            (
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: "
                "| ---: | ---: | ---: | ---: | ---: |"
            ),
        ]
    )
    for run in sorted(runs, key=lambda item: (item["engine"], item["concurrency"])):
        requests = run["requests"]
        output_tokens = run["output_tokens"]
        lines.append(
            "| {engine} | {users} | {ttft50} | {ttft95} | {ttft99} "
            "| {itl50} | {itl95} | {tpot50} | {tpot95} | {tokps} "
            "| {reqps} | {success} | {error} | {cache} |".format(
                engine=run["engine"],
                users=run["concurrency"],
                ttft50=_fmt(run["ttft_ms"].get("p50")),
                ttft95=_fmt(run["ttft_ms"].get("p95")),
                ttft99=_fmt(run["ttft_ms"].get("p99")),
                itl50=_fmt(run["itl_ms"].get("p50")),
                itl95=_fmt(run["itl_ms"].get("p95")),
                tpot50=_fmt(run["tpot_ms"].get("p50")),
                tpot95=_fmt(run["tpot_ms"].get("p95")),
                tokps=_fmt(output_tokens.get("throughput_tps")),
                reqps=_fmt(requests.get("throughput_rps")),
                success=_fmt(requests.get("success_rate_percent")),
                error=_fmt(requests.get("error_rate_percent")),
                cache=(
                    f"{_fmt(run['kv_cache_peak'] * 100, 1)}%"
                    if isinstance(run.get("kv_cache_peak"), (int, float))
                    else "n/a"
                ),
            )
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def plot_results(
    runs: list[dict[str, Any]],
    knees: dict[str, dict[str, Any] | None],
    output: Path,
) -> None:
    engines = sorted({run["engine"] for run in runs})
    colors = {engine: f"C{index % 10}" for index, engine in enumerate(engines)}
    figure, axes = plt.subplots(3, 2, figsize=(16, 15))

    def series(axis, value_path, title, ylabel, percentiles, styles):
        for engine in engines:
            engine_runs = sorted(
                (run for run in runs if run["engine"] == engine),
                key=lambda run: run["concurrency"],
            )
            for percentile, style in zip(percentiles, styles):
                xs, ys = [], []
                for run in engine_runs:
                    value = value_path(run).get(f"p{int(percentile * 100)}")
                    if isinstance(value, (int, float)):
                        xs.append(run["concurrency"])
                        ys.append(value)
                if xs:
                    axis.plot(
                        xs,
                        ys,
                        color=colors[engine],
                        linestyle=style,
                        marker="o",
                        label=f"{engine} P{int(percentile * 100)}",
                    )
        axis.set_title(title)
        axis.set_xlabel("Concurrent users")
        axis.set_ylabel(ylabel)
        axis.grid(True, alpha=0.3)
        axis.legend()

    series(
        axes[0, 0],
        lambda run: run["ttft_ms"],
        "TTFT percentiles",
        "Milliseconds",
        (0.50, 0.95, 0.99),
        ("-", "--", ":"),
    )
    for engine, knee in knees.items():
        if knee:
            axes[0, 0].axvline(
                knee["concurrency"], color=colors[engine], alpha=0.35
            )

    for engine in engines:
        engine_runs = sorted(
            (run for run in runs if run["engine"] == engine),
            key=lambda run: run["concurrency"],
        )
        for metric, percentile, style in (
            ("itl_ms", 0.50, "-"),
            ("itl_ms", 0.95, "--"),
            ("tpot_ms", 0.50, ":"),
            ("tpot_ms", 0.95, "-."),
        ):
            points = [
                (run["concurrency"], run[metric].get(f"p{int(percentile * 100)}"))
                for run in engine_runs
            ]
            points = [(x, y) for x, y in points if isinstance(y, (int, float))]
            if points:
                axes[0, 1].plot(
                    [point[0] for point in points],
                    [point[1] for point in points],
                    color=colors[engine],
                    linestyle=style,
                    marker="o",
                    label=f"{engine} {metric.split('_')[0]} P{int(percentile * 100)}",
                )
    axes[0, 1].set_title("ITL / TPOT percentiles")
    axes[0, 1].set_xlabel("Concurrent users")
    axes[0, 1].set_ylabel("Milliseconds per token")
    axes[0, 1].grid(True, alpha=0.3)
    axes[0, 1].legend()

    for axis, key, title, ylabel in (
        (axes[1, 0], "throughput_tps", "Output token throughput", "Tokens/s"),
        (axes[1, 1], "throughput_rps", "Request throughput", "Requests/s"),
    ):
        for engine in engines:
            engine_runs = sorted(
                (run for run in runs if run["engine"] == engine),
                key=lambda run: run["concurrency"],
            )
            points = [
                (
                    run["concurrency"],
                    (
                        run["output_tokens"].get(key)
                        if key == "throughput_tps"
                        else run["requests"].get(key)
                    ),
                )
                for run in engine_runs
            ]
            points = [(x, y) for x, y in points if isinstance(y, (int, float))]
            if points:
                axis.plot(
                    [point[0] for point in points],
                    [point[1] for point in points],
                    marker="o",
                    color=colors[engine],
                    label=engine,
                )
        axis.set_title(title)
        axis.set_xlabel("Concurrent users")
        axis.set_ylabel(ylabel)
        axis.grid(True, alpha=0.3)
        axis.legend()

    for engine in engines:
        engine_runs = sorted(
            (run for run in runs if run["engine"] == engine),
            key=lambda run: run["concurrency"],
        )
        axes[2, 0].plot(
            [run["concurrency"] for run in engine_runs],
            [run["requests"].get("success_rate_percent") for run in engine_runs],
            marker="o",
            color=colors[engine],
            label=f"{engine} success",
        )
        axes[2, 0].plot(
            [run["concurrency"] for run in engine_runs],
            [run["requests"].get("error_rate_percent") for run in engine_runs],
            linestyle="--",
            marker="x",
            color=colors[engine],
            label=f"{engine} errors",
        )
    axes[2, 0].set_title("Success / error rate")
    axes[2, 0].set_xlabel("Concurrent users")
    axes[2, 0].set_ylabel("Percent")
    axes[2, 0].set_ylim(0, 100)
    axes[2, 0].grid(True, alpha=0.3)
    axes[2, 0].legend()

    for engine in engines:
        engine_runs = sorted(
            (run for run in runs if run["engine"] == engine),
            key=lambda run: run["concurrency"],
        )
        points = [
            (run["concurrency"], run.get("kv_cache_peak"))
            for run in engine_runs
            if isinstance(run.get("kv_cache_peak"), (int, float))
        ]
        if points:
            axes[2, 1].plot(
                [point[0] for point in points],
                [point[1] * 100 for point in points],
                marker="o",
                color=colors[engine],
                label=engine,
            )
    axes[2, 1].axhline(90, color="red", linestyle="--", label="90% knee threshold")
    axes[2, 1].set_title("Peak KV-cache utilization")
    axes[2, 1].set_xlabel("Concurrent users")
    axes[2, 1].set_ylabel("Percent")
    axes[2, 1].set_ylim(0, 105)
    axes[2, 1].grid(True, alpha=0.3)
    axes[2, 1].legend()

    figure.tight_layout()
    output.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output, dpi=160)
    plt.close(figure)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Plot Locust JSON benchmark sweeps and write a Markdown report."
    )
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--vllm", type=Path, required=True)
    parser.add_argument(
        "--output", type=Path, default=Path("results/benchmark-comparison.png")
    )
    parser.add_argument("--markdown", type=Path)
    parser.add_argument("--latency-knee-factor", type=float, default=1.5)
    args = parser.parse_args()
    if args.latency_knee_factor <= 1:
        parser.error("--latency-knee-factor must be greater than 1")

    runs = load_runs(args.baseline) + load_runs(args.vllm)
    knees = detect_knee(runs, args.latency_knee_factor)
    markdown_path = args.markdown or args.output.with_suffix(".md")
    plot_results(runs, knees, args.output)
    write_markdown(runs, knees, markdown_path, args.latency_knee_factor)
    print(f"Saved chart: {args.output}")
    print(f"Saved report: {markdown_path}")


if __name__ == "__main__":
    main()
