# vllm-railway-modal-scaffold

A minimal web app to deploy on **Railway**. It asks for a **Modal** token, starts a
**T4 GPU** in that Modal account, and shows the GPU's live **uptime** and
**estimated cost**. A Stop button shuts the GPU down.

```
browser ──HTTPS──▶ Railway (this app) ──Modal SDK, your token──▶ Modal sandbox (T4 GPU)
```

- The browser only shows the page.
- The Railway app holds your token in memory, starts and stops the GPU, and does the cost math.
- The GPU machine is a Modal **Sandbox** in *your* Modal account, so Modal bills you for it.

## Deploy on Railway

1. Push this repo to GitHub.
2. In Railway, choose **New Project → Deploy from GitHub repo** and pick this repo.
   Railway installs `requirements.txt` and starts the app with the command in `railway.json`.
3. Under **Settings → Networking**, click **Generate Domain**, then open the URL.
4. Create a token at [modal.com](https://modal.com) → Settings → API Tokens, paste the
   token ID and secret, and click **Start GPU**.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn main:app --reload --port 8000
```

## Settings (Railway environment variables, all optional)

| Variable | Default | Meaning |
|---|---|---|
| `GPU_TYPE` | `T4` | Modal GPU type, e.g. `L4`, `A10G` |
| `SANDBOX_CPU` | `0.25` | CPU cores reserved next to the GPU |
| `SANDBOX_MEMORY_MIB` | `1024` | Memory reserved, in MiB |
| `MAX_MINUTES` | `60` | Hard cap: Modal stops the GPU after this long |
| `HEARTBEAT_MINUTES` | `5` | Stop the GPU if no page has checked its status for this long (e.g. tab closed) |
| `RATE_GPU_PER_SEC` | `0.000150` | T4 price, $/s |
| `RATE_CPU_PER_CORE_SEC` | `0.00003942` | Sandbox CPU price, $/core/s |
| `RATE_MEM_PER_GIB_SEC` | `0.00000667` | Sandbox memory price, $/GiB/s |

## About the cost figure

The cost shown is an **estimate**: uptime × the rates above. The rates come from Modal's
public pricing page (Dec 2026). Sandboxes are billed at non-preemptible CPU and memory
rates. Your Modal dashboard shows the real bill, which can differ a little because
billing starts when the container starts, and your plan's free credits apply first.
If Modal changes its prices, update the rate variables.

## How the GPU is always stopped

- The **Stop GPU** button.
- `MAX_MINUTES`, enforced by Modal itself even if this app crashes or restarts.
- A heartbeat: the page checks status every 5 s. If it stops for `HEARTBEAT_MINUTES`,
  the app stops the GPU.

Sessions live in memory, so a Railway restart forgets them. `MAX_MINUTES` still stops
the GPU. To stop one by hand, use the Modal dashboard (app `railway-gpu-scaffold`).

## Files

- `main.py`: FastAPI app with `/api/start`, `/api/status/{id}`, `/api/stop/{id}`, `/api/config`.
- `static/index.html`: the page (plain HTML and JS, no build step).
- `railway.json`, `Procfile`, `requirements.txt`, `.python-version`: deploy config.

## Next steps

Change the sandbox command in `main.py` from `sleep infinity` to a kernel server or
`vllm serve` to actually run work on the GPU.
