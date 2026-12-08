# F6.4 - end-to-end integration and latency results

Generated 2026-12-08T08:06:26+00:00 against the real backend on `http://127.0.0.1:8801` and Chrome via `http://localhost:5173`.

| Measure | Result |
| --- | --- |
| REST ingest (POST /api/v1/alerts) | 23.9 ms |
| REST read (GET /api/v1/alerts/{id}) | 7.1 ms |
| Ingest to alert card on screen (500 ms poll) | 104.3 ms |
| Ingest to screen including the POST | 128.3 ms |
| Operator confirm round trip | 30.8 ms |
| Live channel in use | polling |
| Planned /api/v1/ws/alerts probe | error |
| POST with `track_ids` | HTTP 400 |
| POST with `score` alias | HTTP 400 |

**Verdict:** PASS - all measured checks passed.

## Dependency notes

- F4.4 push is not implemented. The console polls every 500 ms in this run;
  that is the dominant part of the ingest-to-screen figure and it costs one
  extra request per console per poll interval.
- F3.1/F4.1 still reject `track_ids` and `score`. Multi-person highlighting
  and the score alias cannot be accepted until the schema changes; see the
  probe bodies in `e2e-latency.json`.
- The decision path writes `status_by` from the `X-User-Id` header the
  console sends, so operator attribution works end to end.
