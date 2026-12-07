import argparse
import csv
import re
from pathlib import Path

import matplotlib.pyplot as plt


def load_metric(
    directory: Path, metric_name: str, value_column: str = "Average Response Time"
) -> dict[int, float]:
    values = {}
    for path in directory.glob("*_stats.csv"):
        match = re.search(r"sweep-(\d+)_stats\.csv$", path.name)
        if not match:
            continue
        users = int(match.group(1))
        with path.open(newline="", encoding="utf-8") as file:
            for row in csv.DictReader(file):
                if row.get("Name") == metric_name:
                    values[users] = float(row[value_column])
                    break
    if not values:
        raise ValueError(f"No {metric_name} measurements found in {directory}")
    return values


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--vllm", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("results/comparison.png"))
    args = parser.parse_args()

    figure, axes = plt.subplots(1, 3, figsize=(16, 5))
    for axis, metric, title, column, unit in zip(
        axes,
        ("TTFT", "ITL", "chat-completions"),
        ("p95 time to first token", "Mean inter-token latency", "Throughput"),
        ("95%", "Average Response Time", "Requests/s"),
        ("ms", "ms", "req/s"),
    ):
        for label, directory in (("Baseline", args.baseline), ("vLLM", args.vllm)):
            measurements = load_metric(directory, metric, column)
            users = sorted(measurements)
            axis.plot(users, [measurements[count] for count in users], marker="o", label=label)
        axis.set_title(title)
        axis.set_xlabel("Concurrent users")
        axis.set_ylabel(unit)
        axis.grid(True, alpha=0.3)
        axis.legend()
    figure.tight_layout()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(args.output, dpi=160)


if __name__ == "__main__":
    main()

