# RetailIQ 360 on Streamlit Community Cloud

## Publish

1. Sign in to [Community Cloud](https://share.streamlit.io) with the repository owner's GitHub account. Open [the deployment form](https://share.streamlit.io/deploy?repository=sindhupriyamalli29-design%2FRetailIQ_360_Integrated_Capstone&branch=master&mainModule=streamlit_app.py). Check the repository is `sindhupriyamalli29-design/RetailIQ_360_Integrated_Capstone`, branch `master`, entry point `streamlit_app.py`.
2. In Advanced settings select Python 3.13. In Secrets, set the top-level TOML strings `GEMINI_API_KEY` and `REVIEWER_PASSWORD`. Use an independent random password of at least 24 characters. Share only that password with the mentor privately. Never use a GitHub password. Optionally set `GEMINI_MODEL` to an available model supporting structured JSON. The default matches the desktop script.
3. Select Deploy and verify public access in a signed-out browser. Use the app URL from the running deployment, never the setup form. Follow the Final Submission walkthrough. Check model output and all decisions before adding the verified URL to README.md.

See [Streamlit deployment instructions](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy).

## Reviewer access

The app reads the exact, case-sensitive top-level key `REVIEWER_PASSWORD` from `st.secrets`. Place this quoted string above any TOML section header. A nested key or an environment variable alone will not configure the gate. The app trims outer whitespace from the setting and accepts 16 through 256 characters. Enter the resulting password exactly. A random password of at least 24 characters is recommended.

The warning identifies a missing top-level key, a non-string value or a length problem. Correct the entry in the deployed app's Settings → Secrets and save. Refresh after the app updates. Reboot only if the change has not loaded. If the older generic warning persists, check that the deployment tracks master and streamlit_app.py. Changes to the reviewer password invalidate prior access on the next rerun.

## Local verification

Use a clean Python 3.13 environment from the repository root.

~~~powershell
python -m pip install -r requirements.txt
python -m streamlit run streamlit_app.py
~~~

For automated checks, use a checkout without local secrets. Set `$env:PYTHONPATH = "$pwd"` and run `python tests/portal_smoke.py`. The test replaces the Gemini client with a fixture. It cannot verify model availability.

## Data and controls

The app reads portal_snapshot.json and docs/dbt-results.md. On the original workstation only, install DuckDB and run `python prepare_portal.py` to regenerate the snapshot and browser adapter. The script opens the local database read-only, reconciles Silver warehouse counts and regional totals, and extracts the desktop prompt, schema and validation without Tkinter. Review generated changes before publishing.

The dashboard and simulation are public. The reviewer gate expires after 30 minutes. Generation sends one simulated record to Gemini. Requests are limited to 12 attempts per server process per hour with a ten-second cooldown. Restarts reset the counter. Set provider-side quotas as well and rotate the reviewer password after review.

Each decision uses a UUID and UTC timestamp. History is held only in Streamlit session memory. Reset keeps history, locking hides it, and refreshing or disconnecting can discard it. No shared audit database, purchase, transfer or Fabric job is involved. This demonstration is unsuitable for production approvals.
