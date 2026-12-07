import subprocess
import unittest

from nvidia_smi_exporter import render_metrics


class NvidiaSmiExporterTests(unittest.TestCase):
    def test_exports_utilization_memory_temperature_and_power(self) -> None:
        def fake_run(*args, **kwargs):
            return subprocess.CompletedProcess(
                args[0], 0, stdout="0, 76, 8192, 64, 210.5\n", stderr=""
            )

        output = render_metrics(fake_run)

        self.assertIn('DCGM_FI_DEV_GPU_UTIL{gpu="0"} 76', output)
        self.assertIn('DCGM_FI_DEV_FB_USED{gpu="0"} 8192', output)
        self.assertIn('DCGM_FI_DEV_GPU_TEMP{gpu="0"} 64', output)
        self.assertIn('DCGM_FI_DEV_POWER_USAGE{gpu="0"} 210.5', output)
        self.assertIn('metric="DCGM_FI_DEV_POWER_USAGE"} 1', output)

    def test_marks_unsupported_sensor_unavailable_without_failing_scrape(self) -> None:
        def fake_run(*args, **kwargs):
            return subprocess.CompletedProcess(
                args[0], 0, stdout="0, 76, 8192, N/A, [Not Supported]\n", stderr=""
            )

        output = render_metrics(fake_run)

        self.assertNotIn("DCGM_FI_DEV_GPU_TEMP{gpu=", output)
        self.assertIn('metric="DCGM_FI_DEV_GPU_TEMP"} 0', output)
        self.assertIn('metric="DCGM_FI_DEV_POWER_USAGE"} 0', output)

    def test_rejects_empty_or_malformed_nvidia_smi_output(self) -> None:
        for stdout in ("", "0, 76, invalid"):
            with self.subTest(stdout=stdout):

                def fake_run(*args, stdout_value=stdout, **kwargs):
                    return subprocess.CompletedProcess(
                        args[0], 0, stdout=stdout_value, stderr=""
                    )

                with self.assertRaises(ValueError):
                    render_metrics(fake_run)


if __name__ == "__main__":
    unittest.main()
