import hashlib
from azure.core.exceptions import ResourceNotFoundError
import webbrowser
from pathlib import Path

from azure.identity import InteractiveBrowserCredential
from azure.storage.filedatalake import DataLakeServiceClient


# --------------------------------------------------
# RetailIQ 360 - Microsoft Fabric Configuration
# --------------------------------------------------

WORKSPACE_ID = "dd4e5ba4-d09f-4b28-8d50-bd57f41d3080"
LAKEHOUSE_ID = "3735939b-e840-42aa-8780-ce06aa0c0c8e"

ONELAKE_URL = "https://onelake.dfs.fabric.microsoft.com"

# Corrected local Gold export folder
EXPORT_DIR = (
    Path(__file__).resolve().parent
    / "data"
    / "fabric_export"
    / "gold"
)

EXPECTED_FILES = [
    "dim_customer.parquet",
    "dim_product.parquet",
    "dim_date.parquet",
    "fact_sales.parquet",
    "gold_sales_kpis.parquet",
    "gold_returns_kpis.parquet",
    "gold_inventory_kpis.parquet",
    "gold_regional_sales.parquet",
]


# --------------------------------------------------
# Step 1 - Verify Local Gold Parquet Files
# --------------------------------------------------

def verify_local_gold_files():
    print("\nChecking local Gold Parquet files...")
    print("Folder:", EXPORT_DIR)

    missing = []

    for filename in EXPECTED_FILES:
        file_path = EXPORT_DIR / filename

        if file_path.is_file():
            size_mb = file_path.stat().st_size / (1024 * 1024)

            print(
                f"PASS: {filename} ({size_mb:.2f} MB)"
            )
        else:
            print(f"FAIL: {filename} is missing")
            missing.append(filename)

    if missing:
        raise FileNotFoundError(
            f"Missing {len(missing)} required Gold Parquet files."
        )

    print("\nAll 8 Gold Parquet files verified!")


# --------------------------------------------------
# Step 2 - Authenticate Using Microsoft Edge
# --------------------------------------------------

def connect_to_onelake():
    print("\nConnecting to Microsoft OneLake...")
    print("Opening Microsoft sign-in...")

    edge_path = (
        r"C:\Program Files (x86)"
        r"\Microsoft\Edge\Application\msedge.exe"
    )

    webbrowser.register(
        "edge",
        None,
        webbrowser.BackgroundBrowser(edge_path)
    )

    credential = InteractiveBrowserCredential(
        browser="edge"
    )

    service_client = DataLakeServiceClient(
        account_url=ONELAKE_URL,
        credential=credential
    )

    file_system = service_client.get_file_system_client(
        file_system=WORKSPACE_ID
    )

    directory = file_system.get_directory_client(
        f"{LAKEHOUSE_ID}/Files/gold_export"
    )

    # Read-only connection test
    properties = directory.get_directory_properties()

    print("OneLake connection successful!")
    print("Gold export folder verified.")
    print(
        "Directory last modified:",
        properties.last_modified
    )

    return directory


def calculate_sha256(file_path):
    sha256 = hashlib.sha256()

    with open(file_path, "rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            sha256.update(chunk)

    return sha256.hexdigest()


def check_gold_upload_status(directory):
    print("\nChecking OneLake Gold file status...")

    unchanged = 0
    changed = 0
    missing = 0

    for filename in EXPECTED_FILES:
        local_path = EXPORT_DIR / filename
        local_hash = calculate_sha256(local_path)

        remote_file = directory.get_file_client(filename)

        try:
            remote_properties = remote_file.get_file_properties()

            remote_size = remote_properties.size

            if remote_size != local_path.stat().st_size:
                print(f"CHANGED: {filename} (size differs)")
                changed += 1
                continue

            remote_hash = hashlib.sha256()

            stream = remote_file.download_file()

            for chunk in stream.chunks():
                remote_hash.update(chunk)

            if remote_hash.hexdigest() == local_hash:
                print(f"UNCHANGED: {filename}")
                unchanged += 1
            else:
                print(f"CHANGED: {filename} (content differs)")
                changed += 1

        except ResourceNotFoundError:
            print(f"MISSING: {filename} in OneLake")
            missing += 1

    print("\nUpload comparison summary:")
    print("Unchanged:", unchanged)
    print("Changed:", changed)
    print("Missing:", missing)

    return changed, missing

def sync_gold_files(directory):
    print("\nStarting safe Gold file synchronization...")

    from datetime import datetime

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = (
        Path(__file__).resolve().parent
        / "data"
        / "onelake_backups"
        / f"sync_{timestamp}"
    )

    # Prepare the complete upload plan before making changes.
    changes = []
    skipped = 0

    for filename in EXPECTED_FILES:
        local_path = EXPORT_DIR / filename
        if not local_path.is_file():
            raise FileNotFoundError(local_path)

        remote_file = directory.get_file_client(filename)
        local_hash = calculate_sha256(local_path)

        try:
            old_bytes = remote_file.download_file().readall()
        except ResourceNotFoundError:
            old_bytes = None

        if old_bytes is not None:
            old_hash = hashlib.sha256(old_bytes).hexdigest()
            if old_hash == local_hash:
                print(f"SKIPPED: {filename}")
                skipped += 1
                continue

        changes.append((filename, old_bytes, local_hash))

    if not changes:
        print("All files already synchronized.")
        return 0, skipped

    # Back up all files that will change before uploading any.
    backup_dir.mkdir(parents=True, exist_ok=False)

    for filename, old_bytes, _ in changes:
        if old_bytes is not None:
            backup_path = backup_dir / filename
            backup_path.write_bytes(old_bytes)

            if backup_path.read_bytes() != old_bytes:
                raise RuntimeError(
                    f"Backup verification failed: {filename}"
                )

            print(f"BACKUP: {filename}")

    # Upload and verify each changed file.
    attempted = []

    try:
        for filename, _, local_hash in changes:
            remote_file = directory.get_file_client(filename)
            local_path = EXPORT_DIR / filename

            # Track before uploading so partial writes are recoverable.
            attempted.append(filename)

            with open(local_path, "rb") as data:
                remote_file.upload_data(data, overwrite=True)

            verified_hash = hashlib.sha256(
                remote_file.download_file().readall()
            ).hexdigest()

            if verified_hash != local_hash:
                raise RuntimeError(
                    f"Upload verification failed: {filename}"
                )

            print(f"UPLOADED: {filename} | SHA-256 PASS")

    except Exception as error:
        print(f"\nUPLOAD FAILED: {error}")
        print("Attempting rollback...")

        rollback_errors = []

        for filename in reversed(attempted):
            remote_file = directory.get_file_client(filename)
            backup_path = backup_dir / filename

            try:
                if backup_path.exists():
                    original = backup_path.read_bytes()
                    remote_file.upload_data(
                        original,
                        overwrite=True
                    )

                    restored = remote_file.download_file().readall()

                    if hashlib.sha256(restored).digest() != \
                            hashlib.sha256(original).digest():
                        raise RuntimeError(
                            "Restored file hash mismatch"
                        )
                else:
                    remote_file.delete_file()

                print(f"RESTORED: {filename}")

            except Exception as rollback_error:
                rollback_errors.append(
                    f"{filename}: {rollback_error}"
                )

        if rollback_errors:
            raise RuntimeError(
                "Upload failed and rollback was incomplete: "
                + "; ".join(rollback_errors)
            ) from error

        raise RuntimeError(
            "Upload failed; attempted files were rolled back."
        ) from error

    print("\nSynchronization summary:")
    print("Uploaded:", len(changes))
    print("Skipped:", skipped)
    print("Backup folder:", backup_dir)

    return len(changes), skipped


# --------------------------------------------------
# Step 3 - Main Execution
# --------------------------------------------------

def main():
    print("=" * 55)
    print("RetailIQ 360 - Gold Data Automation")
    print("=" * 55)

    # Verify local data before connecting to Fabric
    verify_local_gold_files()

    # Verify Microsoft Fabric OneLake connection
    directory = connect_to_onelake()
    check_gold_upload_status(directory)
    sync_gold_files(directory)

    print("\n" + "=" * 55)
    print("SUCCESS: All prerequisite checks passed!")
    print("Local Gold files: 8/8 verified")
    print("Microsoft OneLake: Connected")
    print("Upload status: Synchronization completed")
    print("=" * 55)


if __name__ == "__main__":
    main()
