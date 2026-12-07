import json

from scripts.plot_benchmark import detect_knee, load_runs, plot_results, write_markdown


def _run(engine, users, ttft_p95, cache_peak=None):
    return {
        "schema_version": 1,
        "engine": engine,
        "concurrency": users,
        "ttft_ms": {"p50": ttft_p95 / 2, "p95": ttft_p95, "p99": ttft_p95 * 1.1},
        "itl_ms": {"p50": 10, "p95": 15},
        "tpot_ms": {"p50": 11, "p95": 16},
        "requests": {
            "throughput_rps": 2,
            "success_rate_percent": 99,
            "error_rate_percent": 1,
        },
        "output_tokens": {"throughput_tps": 128},
        "kv_cache_peak": cache_peak,
    }


def test_load_runs_reads_locust_json_records(tmp_path):
    result_path = tmp_path / "locust-vllm-1.json"
    result_path.write_text(json.dumps(_run("vllm", 1, 100)), encoding="utf-8")

    runs = load_runs(tmp_path)

    assert runs[0]["concurrency"] == 1
    assert runs[0]["engine"] == "vllm"


def test_knee_uses_latency_growth_or_kv_cache_threshold():
    runs = [
        _run("vllm", 1, 100),
        _run("vllm", 10, 140),
        _run("vllm", 25, 180, cache_peak=0.91),
        _run("baseline", 1, 100),
    ]

    knees = detect_knee(runs)

    assert knees["vllm"] == {
        "concurrency": 25,
        "reasons": ["KV-cache >= 90%"],
    }
    assert knees["baseline"] is None


def test_report_and_plot_include_required_metrics(tmp_path):
    runs = [_run("baseline", 1, 100), _run("vllm", 1, 120)]
    knees = detect_knee(runs)
    report_path = tmp_path / "report.md"
    chart_path = tmp_path / "report.png"

    write_markdown(runs, knees, report_path, latency_factor=1.5)
    plot_results(runs, knees, chart_path)

    report = report_path.read_text(encoding="utf-8")
    assert "TTFT P99" in report
    assert "Output tok/s" in report
    assert "Success %" in report
    assert chart_path.is_file()
