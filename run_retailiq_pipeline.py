
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DBT_DIR = BASE_DIR / "retailiq_dbt"


def run_step(name, command):
    print(f"\n{'=' * 65}", flush=True)
    print(f"STARTING: {name}", flush=True)
    print(f"{'=' * 65}", flush=True)

    start = time.monotonic()

    result = subprocess.run(
        command,
        cwd=BASE_DIR,
        check=False,
    )

    elapsed = time.monotonic() - start

    if result.returncode != 0:
        raise RuntimeError(
            f"{name} FAILED with exit code "
            f"{result.returncode}"
        )

    print(
        f"PASS: {name} ({elapsed:.1f} seconds)",
        flush=True,
    )


def main():
    if not DBT_DIR.is_dir():
        raise FileNotFoundError(
            f"dbt project not found: {DBT_DIR}"
        )

    steps = [
        (
            "dbt Gold and Silver transformations",
            [
                "dbt",
                "run",
                "--project-dir",
                str(DBT_DIR),
                "--profiles-dir",
                str(DBT_DIR),
            ],
        ),
        (
            "dbt data quality tests",
            [
                "dbt",
                "test",
                "--project-dir",
                str(DBT_DIR),
                "--profiles-dir",
                str(DBT_DIR),
            ],
        ),
        (
            "Export Gold tables to Parquet",
            [
                sys.executable,
                str(BASE_DIR / "export_gold_to_parquet.py"),
            ],
        ),
        (
            "Synchronize Gold files to OneLake",
            [
                sys.executable,
                str(BASE_DIR / "upload_gold_to_fabric.py"),
            ],
        ),
        (
            "Trigger and monitor Fabric pipeline",
            [
                sys.executable,
                str(BASE_DIR / "trigger_fabric_pipeline.py"),
            ],
        ),
    ]

    print("RetailIQ 360 End-to-End Orchestration")
    print("Stages:", len(steps), flush=True)

    for name, command in steps:
        run_step(name, command)

    print("\n" + "=" * 65)
    print("SUCCESS: ALL 5 PIPELINE STAGES COMPLETED")
    print("=" * 65)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"\nPIPELINE FAILED: {error}", file=sys.stderr)
        sys.exit(1)
