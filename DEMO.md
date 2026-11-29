# Demo Script for Cloud‑Based DevOps CI/CD Pipeline Infrastructure

## Quick reference URLs

| Service | URL |
|---|---|
| Reference UI | http://127.0.0.1:18080/ |
| Reference health | http://127.0.0.1:18080/health |
| Backend API health | http://127.0.0.1:18081/health |
| Prometheus | http://127.0.0.1:19090/ |
| Grafana | http://127.0.0.1:13000/ |
| Alertmanager | http://127.0.0.1:19093/ |

## Step‑by‑step demo (copy‑paste for the teacher)

```
1. Open the Reference UI (http://127.0.0.1:18080/) – note the “Health status: READY”.
2. Switch to Prometheus (http://127.0.0.1:19090/) – verify the *reference* target is **UP**.
3. Open Grafana (http://127.0.0.1:13000/) – display the “Reference request rate” chart.
4. In a terminal run:
   docker compose stop reference
   (the Reference container stops, simulating an outage)
5. After ~45 s, view Alertmanager (http://127.0.0.1:19093/) – the `ReferenceUnavailable` alert is firing.
6. Restart the service:
   docker compose start reference
7. Refresh the UI and Prometheus – the health returns to **READY** and the alert clears.
8. (Optional) Open Chrome DevTools with remote debugging attached (see below) and set a breakpoint in `frontend/static/js/app.js` to illustrate live debugging.
```

## Remote debugging in Chrome (optional)

1. Start Chrome with remote‑debugging port:
   ```
   "C:\Program Files\Google\Chrome\Application\chrome.exe" \
     --remote-debugging-port=9222 \
     --user-data-dir="%USERPROFILE%\chrome-debug"
   ```
2. Open `chrome://inspect` in the new Chrome window and add `localhost:9222` if not present.
3. Attach the DevTools tab you want to debug, set break‑points in the JS files, and reload the page.

## Starting & stopping the whole stack

```powershell
# Start everything (build if needed)
docker compose up --build -d

# When the demo is finished
docker compose down
```

---
*All services are reachable via localhost – no extra network configuration is required for the teacher’s demo.*
