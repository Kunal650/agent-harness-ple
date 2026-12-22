# %% [markdown]
# # Agent Harness — model hosting, SMALL model (Kaggle GPU, private)
#
# Serves **Qwen3-14B Q4_K_M GGUF (9.0 GB, official Qwen repo)** with
# llama-server (OpenAI-compatible `/v1`, tool calling via `--jinja`) on
# ONE Kaggle T4 (16 GB), behind a random API key + free HTTPS tunnel,
# so GitHub Actions `eval-dev` can run PLE dev tasks against it.
#
# Why smaller (2026-12-22): Gemma 4 26B-A4B Q4 (16.8 GB, split across
# 2xT4) died after ~10-13 model calls / 6-18 min on EVERY restart
# (tunnel/server HTTP 502, score 0, no deliverable) despite context
# trims and auto-restart. Qwen3-14B Q4_K_M is 9.0 GB: weights + 64k
# context KV cache (q4_0, ~2.7 GB) + buffers ~= 12-13 GB on a single
# T4, leaving real headroom — the stability fix. Second T4 unused.
# Qwen3-14B: strong tool calling / agent + coding + math reasoning
# for its size, Apache-2.0. Native context 32k; 64k via YaRN
# (--rope-scaling yarn --rope-scale 2 --yarn-orig-ctx 32768, the
# method Qwen's own model card documents for llama-server).
# Dev score will be weak (small model) — expected; artifacts valid
# if documented. Declared Stage-2 model stays Gemini 4 Neon.
#
# Settings: Accelerator = GPU T4 x2 (only GPU 0 used), Internet = ON,
# Private. No gated/competition data in this notebook. Keep session
# running 2-3 h while Actions eval job runs. Free GPU quota only.
#
# SECURITY: API key generated fresh each session, printed ONCE below.
# Copy it + tunnel URL into GitHub secrets MODEL_API_KEY /
# MODEL_BASE_URL. Never commit, never paste in chat. Stop session
# when done — key dies with it.

# %%
import os, subprocess, sys
print(subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True).stdout)
print(subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total",
                      "--format=csv,noheader"], capture_output=True, text=True).stdout)
assert os.path.exists("/dev/nvidia0"), "GPU not enabled: Settings > Accelerator > GPU T4 x2"
os.environ["CUDA_VISIBLE_DEVICES"] = "0"  # single T4 only, no layer split

# %% [markdown]
# ## 1. Build llama.cpp (CUDA, T4 = sm_75) — ~5-10 min first run

# %%
import subprocess, os, shutil
os.chdir("/kaggle/working")
# FIX 2026-12-22: Kaggle CUDA 13.0.88 cmake fails with
# "Target ggml-cuda links to CUDA::cuda_driver but target was not found"
# because FindCUDAToolkit only creates that target when the driver stub
# libcuda.so is found. GGML_CUDA_NO_VMM=ON skips linking cuda_driver
# entirely (VMM not needed on T4). Fallback B adds stub library path.
if not os.path.exists("llama.cpp/build/bin/llama-server"):
    if not os.path.exists("llama.cpp/CMakeLists.txt"):
        subprocess.run(["git", "clone", "--depth", "1",
                        "https://github.com/ggml-org/llama.cpp"], check=True)
    attempts = [
        ["-DGGML_CUDA=ON", "-DCMAKE_CUDA_ARCHITECTURES=75",
         "-DGGML_CUDA_NO_VMM=ON", "-DBUILD_SHARED_LIBS=OFF",
         "-DLLAMA_CURL=ON", "-DCMAKE_BUILD_TYPE=Release"],
        ["-DGGML_CUDA=ON", "-DCMAKE_CUDA_ARCHITECTURES=75",
         "-DBUILD_SHARED_LIBS=OFF", "-DLLAMA_CURL=ON",
         "-DCMAKE_BUILD_TYPE=Release",
         "-DCMAKE_LIBRARY_PATH=/usr/local/cuda/lib64/stubs;/usr/local/cuda/targets/x86_64-linux/lib/stubs",
         "-DCMAKE_EXE_LINKER_FLAGS=-L/usr/local/cuda/lib64/stubs"],
    ]
    built = False
    for i, flags in enumerate(attempts):
        shutil.rmtree("llama.cpp/build", ignore_errors=True)
        print(f"cmake attempt {i+1}:", flags)
        r = subprocess.run(["cmake", "-S", "llama.cpp", "-B", "llama.cpp/build"] + flags)
        if r.returncode != 0:
            print(f"attempt {i+1} configure failed, trying next")
            continue
        r = subprocess.run(["cmake", "--build", "llama.cpp/build", "--config", "Release",
                            "-j", "4", "--target", "llama-server"])
        if r.returncode == 0 and os.path.exists("llama.cpp/build/bin/llama-server"):
            built = True
            break
        print(f"attempt {i+1} build failed, trying next")
    assert built, "llama.cpp build failed both attempts; send Muse the log above"
print("llama-server ready")

# %% [markdown]
# ## 2. Download model GGUF (9.0 GB, a few minutes)

# %%
MODEL_REPO = "Qwen/Qwen3-14B-GGUF"
MODEL_FILE = "Qwen3-14B-Q4_K_M.gguf"
MODEL_NAME = "qwen3-14b"  # must match eval-dev entry model_api suffix
from huggingface_hub import hf_hub_download
model_path = hf_hub_download(MODEL_REPO, MODEL_FILE, local_dir="/kaggle/working/model")
print(model_path, os.path.getsize(model_path) / 1e9, "GB")

# %% [markdown]
# ## 3. Start llama-server with fresh random API key
# Single T4, all layers on GPU 0, 64k context via YaRN x2, 1 slot,
# q4_0 KV cache (halves KV vs q8_0; ~2.7 GB at 64k) so weights+KV
# stay ~12 GB of 16 GB — headroom is the anti-502 fix.

# %%
import secrets, subprocess, time, urllib.request, json
API_KEY = "ple-" + secrets.token_urlsafe(24)
SERVER_CMD = ["/kaggle/working/llama.cpp/build/bin/llama-server",
     "-m", model_path, "--alias", MODEL_NAME,
     "--host", "127.0.0.1", "--port", "8000",
     "--api-key", API_KEY, "--jinja",
     "-ngl", "99", "--main-gpu", "0",
     "-c", "65536", "-np", "1", "--kv-unified",
     "--rope-scaling", "yarn", "--rope-scale", "2",
     "--yarn-orig-ctx", "32768",
     "--cache-type-k", "q4_0", "--cache-type-v", "q4_0", "-fa", "on",
     "--temp", "0.7", "--top-p", "0.8", "--top-k", "20"]
def start_server():
    env = dict(os.environ, CUDA_VISIBLE_DEVICES="0")
    return subprocess.Popen(SERVER_CMD, env=env,
        stdout=open("/kaggle/working/llama-server.log", "a"),
        stderr=subprocess.STDOUT)
def wait_server(tries=60):
    for i in range(tries):
        time.sleep(10)
        try:
            req = urllib.request.Request("http://127.0.0.1:8000/v1/models",
                                         headers={"Authorization": f"Bearer {API_KEY}"})
            print("server up:", urllib.request.urlopen(req, timeout=5).read()[:200])
            return True
        except Exception as e:
            print(i, "waiting...", type(e).__name__)
    print(open("/kaggle/working/llama-server.log").read()[-3000:])
    return False
server = start_server()
assert wait_server(), "llama-server did not start; see log above"
print(subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total",
                      "--format=csv,noheader"], capture_output=True, text=True).stdout)

# %% [markdown]
# ## 4. Health check: tool call must come back as a tool call

# %%
payload = {"model": MODEL_NAME, "max_tokens": 512,
           "messages": [{"role": "user", "content": "List files in /app using the tool."}],
           "tools": [{"type": "function", "function": {
               "name": "bash", "description": "run shell",
               "parameters": {"type": "object",
                              "properties": {"command": {"type": "string"}},
                              "required": ["command"]}}}]}
req = urllib.request.Request("http://127.0.0.1:8000/v1/chat/completions",
                             data=json.dumps(payload).encode(),
                             headers={"Authorization": f"Bearer {API_KEY}",
                                      "Content-Type": "application/json"})
resp = json.load(urllib.request.urlopen(req, timeout=300))
msg = resp["choices"][0]["message"]
print(json.dumps(msg, indent=1)[:1500])
print("usage:", resp.get("usage"))
assert msg.get("tool_calls"), "WARNING: no tool_calls in response - send Muse this output"
print("tool-call health OK:", msg["tool_calls"][0]["function"]["name"])

# %% [markdown]
# ## 5. Free HTTPS tunnels (no account): BOTH, pick the working one
# Primary localhost.run (SSH): no response-time cap, but died with
# the 26B sessions. Fallback Cloudflare quick tunnel: very stable
# connection, BUT returns 524 if a non-streaming response does not
# start within ~125 s — long generations can be cut. So: start
# both, health-check both, prefer localhost.run, print both URLs.

# %%
import re, subprocess, time, urllib.request, urllib.error
def check_url(base):
    try:
        req = urllib.request.Request(base + "/models",
                                     headers={"Authorization": f"Bearer {API_KEY}"})
        return urllib.request.urlopen(req, timeout=30).status
    except Exception as e:
        return type(e).__name__
# --- tunnel A: localhost.run ---
tunnel_a = subprocess.Popen(
    ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ServerAliveInterval=30",
     "-o", "ServerAliveCountMax=10",
     "-R", "80:127.0.0.1:8000", "nokey@localhost.run"],
    stdout=open("/kaggle/working/tunnel-a.log", "w"), stderr=subprocess.STDOUT)
url_a = None
for i in range(24):
    time.sleep(5)
    m = re.search(r"https://[a-z0-9.-]+\.lhr\.life",
                  open("/kaggle/working/tunnel-a.log").read())
    if m:
        url_a = m.group(0); break
print("localhost.run:", url_a, check_url(url_a + "/v1") if url_a else "-")
# --- tunnel B: cloudflared quick tunnel ---
if not os.path.exists("/kaggle/working/cloudflared"):
    subprocess.run(["wget", "-q", "-O", "/kaggle/working/cloudflared",
        "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"],
        check=True)
    subprocess.run(["chmod", "+x", "/kaggle/working/cloudflared"], check=True)
tunnel_b = subprocess.Popen(
    ["/kaggle/working/cloudflared", "tunnel", "--no-autoupdate",
     "--url", "http://127.0.0.1:8000"],
    stdout=open("/kaggle/working/tunnel-b.log", "w"), stderr=subprocess.STDOUT)
url_b = None
for i in range(24):
    time.sleep(5)
    m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com",
                  open("/kaggle/working/tunnel-b.log").read())
    if m:
        url_b = m.group(0); break
print("cloudflare:", url_b, check_url(url_b + "/v1") if url_b else "-")
# --- choose working URL, prefer localhost.run (no 524 cap) ---
BASE_URL = None
for cand in (url_a, url_b):
    if cand and check_url(cand + "/v1") == 200:
        BASE_URL = cand + "/v1"; break
assert BASE_URL, "both tunnels failed; send Muse tunnel-a/b logs"
try:
    urllib.request.urlopen(BASE_URL + "/models", timeout=30)
    print("WARNING: no-key request succeeded!")
except urllib.error.HTTPError as e:
    print("no-key correctly rejected:", e.code)
print("chosen BASE_URL:", BASE_URL)

# %% [markdown]
# ## 6. COPY THESE TWO VALUES INTO GITHUB SECRETS (printed once)

# %%
print("=" * 60)
print("GitHub repo Kunal650/agent-harness-ple > Settings > Secrets and")
print("variables > Actions > update these two secrets:")
print()
print("MODEL_BASE_URL =", BASE_URL)
print("MODEL_API_KEY  =", API_KEY)
print()
print("Backup tunnel URL (only if Muse asks):",
      (url_b if BASE_URL.startswith(url_a or "x") else url_a))
print("=" * 60)
print("Then tell Muse 'done'. Keep this notebook RUNNING (do not close")
print("tab / stop session) while the eval-dev Actions job runs (2-3 h window).")
print("To stop afterwards: interrupt this notebook session; key dies with it.")

# %% [markdown]
# ## 7. Keep-alive (run last; loops until you interrupt)
# Every 2 min: health-check server + chosen tunnel. Dead server ->
# auto-restart same key/port (tunnel survives). Dead tunnel -> warn
# loudly (new URL would need secret update; tell Muse).

# %%
import time, urllib.request
while True:
    try:
        req = urllib.request.Request("http://127.0.0.1:8000/health",
                                     headers={"Authorization": f"Bearer {API_KEY}"})
        s = urllib.request.urlopen(req, timeout=10).status
        t = check_url(BASE_URL)
        print(time.strftime("%H:%M:%S"), "server", s, "| tunnel", t, BASE_URL, flush=True)
        if t != 200:
            print("WARNING tunnel unhealthy - tell Muse if this repeats", flush=True)
    except Exception as e:
        print(time.strftime("%H:%M:%S"), "HEALTH FAIL", e, "- restarting server", flush=True)
        try:
            server.terminate()
        except Exception:
            pass
        server = start_server()
        wait_server(tries=30)
    time.sleep(120)
