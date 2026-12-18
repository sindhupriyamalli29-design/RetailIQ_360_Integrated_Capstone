
import time
import requests
from azure.identity import InteractiveBrowserCredential

WORKSPACE_ID = "dd4e5ba4-d09f-4b28-8d50-bd57f41d3080"
PIPELINE_ID = "e0e78e34-f69c-4722-8b75-e4c83cfc97ef"

BASE_URL = "https://api.fabric.microsoft.com/v1"


def run_fabric_pipeline(timeout_minutes=20):
    credential = InteractiveBrowserCredential(browser="edge")

    token = credential.get_token(
        "https://api.fabric.microsoft.com/.default"
    ).token

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    run_url = (
        f"{BASE_URL}/workspaces/{WORKSPACE_ID}"
        f"/items/{PIPELINE_ID}/jobs/instances"
        f"?jobType=Pipeline"
    )

    print("Triggering RetailIQ 360 Fabric pipeline...")

    response = requests.post(
        run_url,
        headers=headers,
        timeout=60,
    )
    response.raise_for_status()

    location = response.headers.get("Location")

    if not location:
        raise RuntimeError(
            "Fabric did not return a job monitoring URL."
        )

    print("Pipeline triggered successfully.")
    print("Monitoring execution...")

    deadline = time.monotonic() + timeout_minutes * 60

    while time.monotonic() < deadline:
        time.sleep(10)

        status_response = requests.get(
            location,
            headers=headers,
            timeout=60,
        )
        status_response.raise_for_status()

        status = status_response.json().get("status")
        print("Pipeline status:", status)

        if status == "Completed":
            print("SUCCESS: Fabric pipeline completed.")
            return True

        if status in ("Failed", "Cancelled", "Deduped"):
            raise RuntimeError(
                f"Fabric pipeline ended with status: {status}"
            )

    raise TimeoutError(
        "Fabric pipeline monitoring timed out."
    )


if __name__ == "__main__":
    run_fabric_pipeline()
