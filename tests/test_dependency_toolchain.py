"""Keep the certificate-trust security baseline in runtime and CI tooling."""

import io
import os
import re
import struct
import subprocess
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import PackageNotFoundError, requires
from pathlib import Path

import pytest
import yaml
from packaging.requirements import Requirement
from packaging.version import Version


def test_ci_and_container_uv_pins_include_the_fixed_certificate_store():
    root = Path(__file__).resolve().parents[1]
    if root == Path("/app") and Path("/.dockerenv").is_file() and not (root / ".git").exists():
        pytest.skip("Runtime images omit workflow and Docker build metadata")
    workflow = yaml.safe_load((root / ".github/workflows/ci.yml").read_text())
    # New CI checks belong in the shared runner so the pre-push gate cannot drift.
    assert set(workflow["jobs"]) == {"offline"}
    assert [step["run"] for step in workflow["jobs"]["offline"]["steps"] if "run" in step] == [
        "bash scripts/ci.sh"
    ]
    setup = next(
        step
        for step in workflow["jobs"]["offline"]["steps"]
        if step.get("uses", "").startswith("astral-sh/setup-uv@")
    )
    assert setup["with"]["require-checksums"] is True
    version = Version(setup["with"]["version"])
    assert version >= Version("0.13.10")
    assert re.fullmatch(r"[a-f0-9]{64}", setup["with"]["checksum"])
    for name in ("scripts/ci.sh", ".github/hooks/pre-push"):
        source = (root / name).read_text()
        assert source.index("bash scripts/require-safe-uv.sh") < source.index("exec uv run")
    runner = (root / "scripts/ci-run.sh").read_text()
    assert f"uv=={version}" in runner
    native_python = re.search(r"--python (3\.\d+\.\d+)", runner)
    assert native_python and Version(native_python[1]) >= Version("3.13.18")
    for name in (
        "Dockerfile",
        "experiments/pipecat/Dockerfile",
        "experiments/pipecat/Dockerfile.phone",
    ):
        source = (root / name).read_text()
        pin = re.search(r"astral-sh/uv:([0-9.]+)@sha256:([a-f0-9]{64})", source)
        assert pin and Version(pin[1]) == version
    for name in (
        "Dockerfile",
        "experiments/pipecat/Dockerfile",
        "experiments/pipecat/Dockerfile.phone",
        "experiments/pipecat/Dockerfile.tunnel",
    ):
        source = (root / name).read_text()
        pins = re.findall(r"FROM python:([0-9.]+)-slim@sha256:([a-f0-9]{64})", source)
        assert pins and all(Version(pin) >= Version("3.13.18") for pin, _ in pins)


def test_pipecat_supports_the_fixed_pillow_without_an_override():
    try:
        requirements = requires("pipecat-ai")
    except PackageNotFoundError:
        pytest.skip("Pipecat is an optional dependency in the base image")
    pillow = next(
        Requirement(raw) for raw in requirements if Requirement(raw).name.lower() == "pillow"
    )
    assert "13.0.0" in pillow.specifier


@pytest.mark.parametrize(
    ("version", "allowed"),
    [("0.13.5", False), ("0.13.9", False), ("0.13.10", True), ("0.14.0", True), ("unknown", False)],
)
def test_uv_bootstrap_rejects_vulnerable_and_unrecognized_tools(version, allowed):
    root = Path(__file__).resolve().parents[1]
    # CI deliberately mounts /tmp noexec. Stub version output inside Bash,
    # preserving that policy instead of executing a temporary fake binary.
    result = subprocess.run(
        [
            "bash",
            "-c",
            'uv() { printf "uv %s\\n" "$UV_FIXTURE_VERSION"; }; source "$1"',
            "fixture",
            str(root / "scripts/require-safe-uv.sh"),
        ],
        env={**os.environ, "UV_FIXTURE_VERSION": version},
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) == allowed, result.stderr


def test_uv_rejects_conflicting_wheel_zip_sizes(tmp_path):
    class StreamingBuffer(io.BytesIO):
        def seek(self, *args):
            raise OSError("stream is not seekable")

    buffer = StreamingBuffer()
    info = "dots_uv_zip_fixture-0.0.0.dist-info/"
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("dots_uv_zip_fixture/data.txt", "Synthetic inert archive fixture.\n")
        archive.writestr(
            info + "METADATA", "Metadata-Version: 2.1\nName: dots-uv-zip-fixture\nVersion: 0.0.0\n"
        )
        archive.writestr(
            info + "WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        )
        archive.writestr(info + "RECORD", "")
    raw = bytearray(buffer.getvalue())
    wheel = tmp_path / "dots_uv_zip_fixture-0.0.0-py3-none-any.whl"
    wheel.write_bytes(raw)

    class WheelServer(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            if self.path != "/" + wheel.name:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(wheel.stat().st_size))
            self.end_headers()

        def do_GET(self):
            if self.path != "/" + wheel.name:
                self.send_error(404)
                return
            body = wheel.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), WheelServer) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def install(target):
            return subprocess.run(
                [
                    "uv",
                    "--no-cache",
                    "pip",
                    "install",
                    "--no-index",
                    "--no-deps",
                    "--python",
                    sys.executable,
                    "--target",
                    str(target),
                    f"http://127.0.0.1:{server.server_port}/{wheel.name}",
                ],
                capture_output=True,
                text=True,
                check=False,
            )

        try:
            valid = install(tmp_path / "valid")
            assert valid.returncode == 0, valid.stderr
            assert (
                tmp_path / "valid/dots_uv_zip_fixture/data.txt"
            ).read_text() == "Synthetic inert archive fixture.\n"
            central = raw.index(b"PK\x01\x02")
            assert struct.unpack_from("<H", raw, central + 8)[0] & 8  # Uses a data descriptor.
            size = struct.unpack_from("<I", raw, central + 20)[0]
            struct.pack_into("<I", raw, central + 20, size - 1)
            wheel.write_bytes(raw)
            malformed = install(tmp_path / "malformed")
            assert malformed.returncode != 0, "uv accepted conflicting ZIP compressed sizes"
            assert "conflicting compressed sizes" in malformed.stderr.lower(), malformed.stderr
        finally:
            server.shutdown()
