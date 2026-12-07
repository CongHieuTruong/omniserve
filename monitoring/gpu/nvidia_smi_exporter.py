import csv
import logging
import subprocess
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO

METRICS = (
    ("utilization.gpu", "DCGM_FI_DEV_GPU_UTIL", "GPU utilization in percent", "%"),
    ("memory.used", "DCGM_FI_DEV_FB_USED", "GPU framebuffer memory used in MiB", "MiB"),
    ("temperature.gpu", "DCGM_FI_DEV_GPU_TEMP", "GPU temperature in Celsius", "C"),
    ("power.draw", "DCGM_FI_DEV_POWER_USAGE", "GPU power draw in watts", "W"),
)
QUERY = ",".join(("index", *(column for column, _, _, _ in METRICS)))
logger = logging.getLogger(__name__)


def render_metrics(
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    result = run(
        [
            "nvidia-smi",
            f"--query-gpu={QUERY}",
            "--format=csv,noheader,nounits",
        ],
        capture_output=True,
        check=True,
        text=True,
        timeout=4,
    )
    rows = list(csv.reader(StringIO(result.stdout), skipinitialspace=True))
    if not rows:
        raise ValueError("nvidia-smi returned no GPUs")

    lines = []
    for _, metric_name, description, _ in METRICS:
        lines.extend(
            (f"# HELP {metric_name} {description}.", f"# TYPE {metric_name} gauge")
        )
    lines.extend(
        (
            "# HELP omniserve_gpu_exporter_metric_available 1 if the GPU metric is available.",
            "# TYPE omniserve_gpu_exporter_metric_available gauge",
        )
    )

    for row in rows:
        if len(row) != len(METRICS) + 1:
            raise ValueError("nvidia-smi returned an unexpected number of fields")
        gpu = str(int(row[0]))
        for value, (_, metric_name, _, _) in zip(row[1:], METRICS):
            try:
                number = float(value)
            except ValueError:
                if value.strip().lower() not in {"n/a", "[not supported]"}:
                    raise ValueError(
                        f"nvidia-smi returned an invalid value for {metric_name}"
                    ) from None
                lines.append(
                    "omniserve_gpu_exporter_metric_available"
                    f'{{gpu="{gpu}",metric="{metric_name}"}} 0'
                )
                continue
            lines.append(f'{metric_name}{{gpu="{gpu}"}} {number:g}')
            lines.append(
                "omniserve_gpu_exporter_metric_available"
                f'{{gpu="{gpu}",metric="{metric_name}"}} 1'
            )
    return "\n".join(lines) + "\n"


class MetricsHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path != "/metrics":
            self.send_error(404)
            return
        try:
            body = render_metrics().encode("utf-8")
        except (OSError, subprocess.SubprocessError, ValueError):
            logger.exception("Failed to collect GPU metrics with nvidia-smi")
            self.send_error(503, "nvidia-smi GPU metrics are unavailable")
            return

        self.send_response(200)
        self.send_header(
            "Content-Type", "text/plain; version=0.0.4; charset=utf-8"
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        logger.info("%s - %s", self.address_string(), format % args)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    with ThreadingHTTPServer(("0.0.0.0", 9400), MetricsHandler) as server:
        logger.info("nvidia-smi exporter listening on :9400")
        server.serve_forever()
