"""Assemble the example application locally; never deploy or create resources."""

import argparse
import shutil
from pathlib import Path


def stage(output: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    wheel = root / "dist/app_telemetry-0.3.0-py3-none-any.whl"
    if not wheel.is_file():
        raise FileNotFoundError("Build the Python wheel first with uv build")
    if output.exists() and any(output.iterdir()):
        raise FileExistsError("Choose an empty staging directory to avoid overwriting files")
    (output / "dist").mkdir(parents=True, exist_ok=True)
    for name in ("app.py", "app.yaml", "requirements.txt", "telemetry.yaml"):
        shutil.copy2(root / "examples/litestar_app" / name, output / name)
    shutil.copy2(wheel, output / "dist" / wheel.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/app"))
    stage(parser.parse_args().output)
