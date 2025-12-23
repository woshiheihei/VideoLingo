# AGENTS

## Run (Streamlit)

From the project root:

```bash
cd /home/weibao/code/python/tmp/dubbing/VideoLingo \
  && .venv/bin/streamlit run st.py --server.port 8501 --server.address 0.0.0.0
```

To run it in the background (detached) and write logs:

```bash
cd /home/weibao/code/python/tmp/dubbing/VideoLingo \
  && nohup .venv/bin/streamlit run st.py --server.port 8501 --server.address 0.0.0.0 \
    > .streamlit-8501.log 2>&1 &
echo $! > .streamlit-8501.pid
```

- URL (local): `http://127.0.0.1:8501`
- URL (LAN / remote): `http://<host-ip>:8501` (requires network access / firewall rules)

## Stop

If you started it in a terminal foreground, press `Ctrl+C`.

If it is running in the background:

```bash
# Find the process using the port
ss -ltnp | grep ':8501' || true

# Or kill by saved PID (if available)
test -f .streamlit-8501.pid && kill "$(cat .streamlit-8501.pid)" || true

# Kill by port (may require sudo)
sudo fuser -k 8501/tcp || true
```

## Troubleshooting

- **Port already in use**: stop the existing process (`sudo fuser -k 8501/tcp`).
- **Missing dependencies**: install from `requirements.txt` into the venv, then retry.
- **Not reachable from another machine**:
  - confirm it is bound to `0.0.0.0`
  - allow TCP `8501` in firewall/security group
  - verify you are using the correct host IP.
