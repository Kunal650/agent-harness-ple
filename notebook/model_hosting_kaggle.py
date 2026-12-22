# %% [markdown]
# # Agent Harness — model hosting (Kaggle GPU, private)
#
# Serves **Gemma 4 26B-A4B-it Q4_K_M GGUF (16.8 GB)** with llama-server
# (OpenAI-compatible `/v1`, tool calling via `--jinja`) on Kaggle T4 x2,
# behind a random API key + free HTTPS tunnel, so GitHub Actions
# `eval-dev` workflow can run PLE dev tasks against it.
#
# Why Gemma 4 26B, not gpt-oss-120b: gpt-oss-120b Q4 GGUF is ~63 GB —
# does not fit 2x16 GB VRAM (needs ~48 GB system RAM offload, slow).
# Gemma 4 26B-A4B-it Q4_K_M is 16.8 GB, fits across 2x T4 with room for
# 64k context KV cache (q8_0). Dev leaderboard Gemma score is weak
# (~0.05) — expected; artifacts are still valid if documented.
# Fallback if download/build fails: set MODEL_REPO/MODEL_FILE below to a
# smaller GGUF (e.g. gpt-oss-20b Q4 ~12 GB) and MODEL_NAME accordingly,
# and update eval-dev entry copy name to match.
#
# Settings required: Accelerator = GPU T4 x2, Internet = ON, Private.
# No gated/competition data in this notebook. Session window 2-3 h:
# keep this notebook running while the Actions eval job runs.
# Cost: Kaggle free GPU quota only (~30 h/week). No paid API.
#
# SECURITY: the API key is generated fresh each session and printed ONCE
# below. Copy it + tunnel URL into GitHub Actions secrets
# MODEL_API_KEY / MODEL_BASE_URL. Never commit them, never paste in chat.
# Anyone with URL+key can use your GPU — stop the session when done.

# %%
import os, subprocess, sys
print(subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True).stdout)
print(subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total",
                      "--format=csv,noheader"], capture_output=True, text=True).stdout)
assert os.path.exists("/dev/nvidia0"), "GPU not enabled: Settings > Accelerator > GPU T4 x2"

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
# ## 2. Download model GGUF (~16.8 GB, a few minutes)

# %%
MODEL_REPO = "SoAIHQ/gemma-4-26B-A4B-it-GGUF"
MODEL_FILE = "gemma-4-26B-A4B-it-Q4_K_M.gguf"
MODEL_NAME = "gemma-4-26b-it"  # must match eval-dev entry model_api suffix
from huggingface_hub import hf_hub_download
model_path = hf_hub_download(MODEL_REPO, MODEL_FILE, local_dir="/kaggle/working/model")
print(model_path, os.path.getsize(model_path) / 1e9, "GB")

# %% [markdown]
# ## 3. Start llama-server with fresh random API key
# Context 32k, 1 slot: 64k/2-slot session died mid-task 2026-12-22
# (13 model calls then tunnel 502); smaller KV = less OOM/crash risk.
# flash attention, all layers on GPU split across both T4s.

# %%
import secrets, subprocess, time, urllib.request, json
API_KEY = "ple-" + secrets.token_urlsafe(24)
server = subprocess.Popen(
    ["/kaggle/working/llama.cpp/build/bin/llama-server",
     "-m", model_path, "--alias", MODEL_NAME,
     "--host", "127.0.0.1", "--port", "8000",
     "--api-key", API_KEY, "--jinja",
     "-ngl", "99", "--split-mode", "layer", "--tensor-split", "1,1",
     "-c", "32768", "-np", "1", "--kv-unified",
     "--cache-type-k", "q8_0", "--cache-type-v", "q8_0", "-fa", "on",
     "--temp", "1.0", "--top-p", "0.95", "--top-k", "64"],
    stdout=open("/kaggle/working/llama-server.log", "w"),
    stderr=subprocess.STDOUT)
for i in range(60):
    time.sleep(10)
    try:
        req = urllib.request.Request("http://127.0.0.1:8000/v1/models",
                                     headers={"Authorization": f"Bearer {API_KEY}"})
        print("server up:", urllib.request.urlopen(req, timeout=5).read()[:200])
        break
    except Exception as e:
        print(i, "waiting...", type(e).__name__)
else:
    print(open("/kaggle/working/llama-server.log").read()[-3000:])
    raise RuntimeError("llama-server did not start; see log above")

# %% [markdown]
# ## 4. Health check: tool call must come back as a tool call

# %%
payload = {"model": MODEL_NAME, "max_tokens": 256,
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
print(json.dumps(resp["choices"][0]["message"], indent=1)[:1500])
print("usage:", resp.get("usage"))

# %% [markdown]
# ## 5. Free HTTPS tunnel (no account): localhost.run via SSH
# Chosen over Cloudflare quick tunnel because our harness is
# non-streaming and Cloudflare returns 524 if a response does not
# start within ~125 s; long generations would be cut.
# Fallback: cloudflared quick tunnel (download binary, tunnel --url).

# %%
import re, subprocess, time
tunnel = subprocess.Popen(
    ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ServerAliveInterval=30",
     "-R", "80:127.0.0.1:8000", "nokey@localhost.run"],
    stdout=open("/kaggle/working/tunnel.log", "w"), stderr=subprocess.STDOUT)
url = None
for i in range(30):
    time.sleep(5)
    log = open("/kaggle/working/tunnel.log").read()
    m = re.search(r"https://[a-z0-9.-]+\.lhr\.life", log)
    if m:
        url = m.group(0)
        break
print("tunnel log tail:", open("/kaggle/working/tunnel.log").read()[-500:])
assert url, "tunnel failed; see log, try cloudflared fallback in comments"
BASE_URL = url + "/v1"
# verify through tunnel with key, and 401 without key
req = urllib.request.Request(BASE_URL + "/models",
                             headers={"Authorization": f"Bearer {API_KEY}"})
print("via tunnel:", urllib.request.urlopen(req, timeout=30).status)
try:
    urllib.request.urlopen(BASE_URL + "/models", timeout=30)
    print("WARNING: no-key request succeeded!")
except urllib.error.HTTPError as e:
    print("no-key correctly rejected:", e.code)

# %% [markdown]
# ## 6. COPY THESE TWO VALUES INTO GITHUB SECRETS (printed once)

# %%
print("=" * 60)
print("GitHub repo Kunal650/agent-harness-ple > Settings > Secrets and")
print("variables > Actions > New repository secret (update if exists):")
print()
print("MODEL_BASE_URL =", BASE_URL)
print("MODEL_API_KEY  =", API_KEY)
print("=" * 60)
print("Then tell Muse 'done'. Keep this notebook RUNNING (do not close")
print("tab / stop session) while the eval-dev Actions job runs (2-3 h window).")
print("To stop afterwards: interrupt this notebook session; key dies with it.")

# %% [markdown]
# ## 7. Keep-alive (run this cell last; it loops until you interrupt)
# Prints server/tunnel health every 5 min. Interrupt (stop button)
# when Muse says the eval job is finished.

# %%
import time, urllib.request
while True:
    try:
        req = urllib.request.Request("http://127.0.0.1:8000/health",
                                     headers={"Authorization": f"Bearer {API_KEY}"})
        print(time.strftime("%H:%M:%S"), "server", urllib.request.urlopen(req, timeout=10).status,
              "| tunnel", BASE_URL, flush=True)
    except Exception as e:
        print(time.strftime("%H:%M:%S"), "HEALTH FAIL", e, "- restarting server", flush=True)
        try:
            server.terminate()
        except Exception:
            pass
        server = subprocess.Popen(
            ["/kaggle/working/llama.cpp/build/bin/llama-server",
             "-m", model_path, "--alias", MODEL_NAME,
             "--host", "127.0.0.1", "--port", "8000",
             "--api-key", API_KEY, "--jinja",
             "-ngl", "99", "--split-mode", "layer", "--tensor-split", "1,1",
             "-c", "32768", "-np", "1", "--kv-unified",
             "--cache-type-k", "q8_0", "--cache-type-v", "q8_0", "-fa", "on",
             "--temp", "1.0", "--top-p", "0.95", "--top-k", "64"],
            stdout=open("/kaggle/working/llama-server.log", "a"),
            stderr=subprocess.STDOUT)
        time.sleep(60)
    time.sleep(300)
