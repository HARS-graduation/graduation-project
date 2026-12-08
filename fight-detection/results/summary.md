# Fight detection QA summary

Generated 2026-12-08T08:06:26+00:00.

| Suite | Status | Time | Tail |
| --- | --- | --- | --- |
| javascript-unit | PASS | 0.5 s | ✔ mock list filters by camera, status and sensitivity (36.9318ms)<br>✔ mock decisions are one-way and a second decision is a 409 (15.9474ms)<br>✔ mock live trigger emits a contract-shaped event with tracks (0.492ms)<br>✔ mock failure modes surface as API errors (29.8299ms)<br>ℹ tests 32<br>ℹ suites 0<br>ℹ pass 32<br>ℹ fail 0<br>ℹ cancelled 0<br>ℹ skipped 0<br>ℹ todo 0<br>ℹ duration_ms 459.0566 |
| python-api-and-rules | PASS | 1.6 s | ..............xx.........                                                [100%]<br>============================== warnings summary ===============================<br>..\..\..\..\Packages\PythonSoftwareFoundation.Python.3.11_qbz5n2kfra8p0\LocalCache\local-packages\Python311\site-packages\fastapi\testclient.py:1<br>  C:\Users\moham\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.11_qbz5n2kfra8p0\LocalCache\local-packages\Python311\site-packages\fastapi\testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.<br>    from starlette.testclient import TestClient as TestClient  # noqa<br><br>-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html<br>23 passed, 2 xfailed, 1 warning in 1.14s |
| browser-ui | PASS | 5.2 s | PASS  UI-05   Sensitivity 100 reveals the lowest-scoring fight         6 shown, 1 outside the 40% floor<br>PASS  UI-06   Camera and status filters combine                        CAM-002 + confirmed = EVT-1002<br>PASS  UI-07   Search matches camera, reason and track id               parking matched EVT-1005<br>PASS  UI-08   Confirm decision updates the card and locks the buttons  confirmed, buttons disabled, card updated<br>PASS  UI-09   Simulate live alert prepends one event                   live event EVT-LIVE-01 added<br>PASS  UI-10   Keyboard selection moves through visible alerts          selection moved from EVT-1001 to EVT-1002<br>PASS  UI-11   Offline backend shows a recoverable error, data stays    error box + retry visible<br>PASS  UI-12   HTTP mode with no backend fails safely                   HTTP adapter reported unreachable, no crash<br>PASS  UI-13   Dismissed alert cannot be decided again                  dismissed alert locked<br>PASS  UI-14   Small viewport keeps the alert panel usable              stacked layout at 760 px<br><br>14 passed, 0 failed, 14 checks |
| end-to-end-latency | PASS | 6.7 s | F6.4: ingest 23.9 ms, screen 104.3 ms, decision 30.8 ms, channel polling, ws/alerts error -> PASS |
| model-behaviour | PASS | 0.1 s | F6.2 harness (dependency-blocked, illustrative scores): precision 0.67, recall 0.50, F1 0.57 at threshold 0.65<br>wrote qa\fight-detection\results\model-behavior.json and qa\fight-detection\results\model-behavior.md |

Browser UI: 14/14 checks passed.

End to end: PASS (polling), ingest-to-screen 104.3 ms, decision 30.8 ms.

| E2E check | Result |
| --- | --- |
| ingest_201 | pass |
| stored_as_fight | pass |
| screen_within_3s | pass |
| decision_persisted | pass |
| decision_under_1s | pass |
| push_endpoint_available | not met (dependency) |
| track_ids_accepted | not met (dependency) |
| score_alias_accepted | not met (dependency) |

Model harness: blocked, precision 0.667, recall 0.5, F1 0.571 on illustrative scores.

**Suite verdict:** PASS
