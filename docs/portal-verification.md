# Portal verification

| Check | Result |
| --- | --- |
| Snapshot | Regional transactions and net sales reconcile to Gold. Warehouse candidate counts reconcile to 30,378. Baseline stock and reorder level match Silver. |
| Local browser | A new headless Edge profile opened the local overview, loaded 1,000,095 dashboard transactions and simulated HIGH risk with a gap of 54. |
| Streamlit AppTest | Six pages rendered. North returned 200,317 transactions. Stock changed from 500 to 20 against a threshold of 74. Reset restored 500. |
| Access control | Locked controls and incorrect reviewer password tested. Locking hid audit history. |
| Mocked Gemini | The desktop response validation accepted the test fixture. Approve, Reject and Skip created distinct session records with NOT_EXECUTED and survived demo reset. |
| Live Gemini | Pending a configured hosting key and a supported model. No live inference was used in tests. |
| Streamlit Community Cloud | Pending authenticated deployment and signed-out verification of the running URL. |

The [test script](../tests/portal_smoke.py) exercises the local interface. No private audit history was imported. No Fabric runs were requested.
