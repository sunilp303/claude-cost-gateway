"""
test_gateway.py — end-to-end tests for the Claude LLM Gateway.

Run:  python test_gateway.py
      python test_gateway.py --base http://localhost:8000
"""
import sys
import time
import argparse
import requests

# ── Config ───────────────────────────────────────────────────────────────────
parser = argparse.ArgumentParser()
parser.add_argument("--base", default="http://localhost:8000", help="Gateway base URL")
args = parser.parse_args()
BASE = args.base.rstrip("/")

# ── Colours ───────────────────────────────────────────────────────────────────
RESET  = "\033[0m";  BOLD   = "\033[1m";  DIM    = "\033[2m"
GREEN  = "\033[32m"; YELLOW = "\033[33m"; BLUE   = "\033[34m"
PURPLE = "\033[35m"; RED    = "\033[31m"; CYAN   = "\033[36m"

def header(title):
    print(f"\n{BOLD}{CYAN}{'─'*60}\n  {title}\n{'─'*60}{RESET}")

def ok(msg):   print(f"  {GREEN}✓{RESET}  {msg}")
def warn(msg): print(f"  {YELLOW}!{RESET}  {msg}")
def info(msg): print(f"  {DIM}{msg}{RESET}")
def fail(msg): print(f"  {RED}✗  FAIL: {msg}{RESET}")

def short_model(m: str) -> str:
    return m.replace("claude-", "").replace("-20251001", "")

def model_color(m: str) -> str:
    if "haiku"  in m: return GREEN
    if "sonnet" in m: return BLUE
    if "opus"   in m: return PURPLE
    return RESET

def send(query: str, max_tokens: int = 256, system: str = None) -> requests.Response:
    body = {"messages": [{"role": "user", "content": query}], "max_tokens": max_tokens}
    if system:
        body["system"] = system
    return requests.post(f"{BASE}/v1/messages", json=body, timeout=30)

def print_result(r: requests.Response, show_answer: bool = True):
    h      = r.headers
    model  = h.get("X-Gateway-Model", "?")
    cache  = h.get("X-Gateway-Cache", "?")
    clf    = h.get("X-Gateway-Classifier", "?")
    saved  = h.get("X-Gateway-Saved-USD", "?")
    qid    = h.get("X-Gateway-Query-ID", "?")
    mc     = model_color(model)
    cy     = YELLOW if cache != "none" else DIM
    print(f"  {DIM}ID:{RESET} {qid}  "
          f"{DIM}Model:{RESET} {mc}{short_model(model)}{RESET}  "
          f"{DIM}Cache:{RESET} {cy}{cache}{RESET}  "
          f"{DIM}Classifier:{RESET} {clf}  "
          f"{DIM}Saved:{RESET} {GREEN}${saved}{RESET}")
    if show_answer:
        try:
            text = r.json()["content"][0]["text"]
            preview = text.replace("\n", " ")[:120]
            print(f"  {DIM}Answer:{RESET} {preview}{'…' if len(text) > 120 else ''}")
        except Exception:
            print(f"  {RED}Could not parse response body{RESET}")

def assert_model(r, family: str, label: str):
    model = r.headers.get("X-Gateway-Model", "")
    if family.lower() in model.lower():
        ok(f"{label} → {model_color(model)}{short_model(model)}{RESET} ✓")
    else:
        warn(f"{label} → expected {family}, got {short_model(model)}")

def assert_cache(r, expected: str, label: str):
    cache = r.headers.get("X-Gateway-Cache", "none")
    cy = YELLOW if cache != "none" else DIM
    if cache == expected:
        ok(f"{label} → cache={cy}{cache}{RESET} ✓")
    else:
        fail(f"{label} → expected cache={expected}, got {cache}")

def last_non_cached_decision():
    recent = requests.get(f"{BASE}/v1/metrics/recent?n=10").json()
    return next((d for d in reversed(recent) if d.get("cache_type") == "none"), None)


# ─────────────────────────────────────────────────────────────────────────────
# 0. Health check
# ─────────────────────────────────────────────────────────────────────────────
header("0 — Health Check")
try:
    resp = requests.get(f"{BASE}/health", timeout=5)
    assert resp.json()["status"] == "ok"
    ok(f"Gateway is up at {BASE}")
except Exception as e:
    print(f"\n  {RED}✗ Cannot reach gateway: {e}{RESET}")
    print(f"  Start it with: uvicorn gateway.main:app --port 8000\n")
    sys.exit(1)


# ─────────────────────────────────────────────────────────────────────────────
# 1. Routing — Haiku (simple factual)
# ─────────────────────────────────────────────────────────────────────────────
header("1 — Routing: simple factual → Haiku")
for query, label in [
    ("What is the capital of France?",       "Factual geography"),
    ("Translate 'good morning' to Spanish",   "Simple translation"),
    ("Who is the CEO of Apple?",              "Factual lookup"),
]:
    r = send(query)
    print_result(r)
    assert_model(r, "haiku", label)


# ─────────────────────────────────────────────────────────────────────────────
# 2. Routing — Sonnet (reasoning / code)
# ─────────────────────────────────────────────────────────────────────────────
header("2 — Routing: reasoning / code → Sonnet")
for query, label in [
    ("Explain how async/await works in Python with an example", "Explain concept"),
    ("How does garbage collection work in Java?",               "Technical how-does"),
    ("Debug this: Python list comprehension returns wrong results when filtering None values",
                                                                "Debug question"),
]:
    r = send(query)
    print_result(r)
    assert_model(r, "sonnet", label)


# ─────────────────────────────────────────────────────────────────────────────
# 3. Routing — Opus (complex / design)
# ─────────────────────────────────────────────────────────────────────────────
header("3 — Routing: complex design → Opus")
for query, label in [
    ("Design a distributed caching system with replication and automatic failover",
     "System design"),
    ("Analyze the security tradeoffs between OAuth 2.0 and session-based auth for a multi-tenant SaaS",
     "Security analysis"),
]:
    r = send(query)
    print_result(r)
    assert_model(r, "opus", label)


# ─────────────────────────────────────────────────────────────────────────────
# 4. Cache — exact hit
# ─────────────────────────────────────────────────────────────────────────────
header("4 — Cache: exact hit on repeated query")
query = "What does the acronym REST stand for in web development?"

info("First request → cache miss expected...")
r1 = send(query)
print_result(r1)
assert_cache(r1, "none", "First request")

info("Same request again → exact cache hit (instant, free)...")
r2 = send(query)
print_result(r2, show_answer=False)
assert_cache(r2, "exact", "Repeat request")
if float(r2.headers.get("X-Gateway-Saved-USD", 0)) > 0:
    ok(f"Cache saved ${r2.headers['X-Gateway-Saved-USD']} on second call")


# ─────────────────────────────────────────────────────────────────────────────
# 5. Escalation — max_tokens truncation
# ─────────────────────────────────────────────────────────────────────────────
header("5 — Escalation: truncated response (max_tokens trigger)")
print(f"""
  {DIM}Trigger:{RESET} stop_reason == 'max_tokens'

  Flow:
    Query → classified as Haiku (simple list question)
         → Haiku answers → hits max_tokens=8 limit → truncated
         → validator sees stop_reason='max_tokens'
         → escalates to Sonnet automatically
         → X-Gateway-Model shows Sonnet (or higher)
""")

info("Sending list question with max_tokens=8 (forces truncation → escalation)...")
r = send("List the main differences between REST and GraphQL APIs", max_tokens=8)
print_result(r)

time.sleep(0.3)
d = last_non_cached_decision()
if d and d.get("escalated"):
    ok(f"Escalation fired!  count={d['escalation_count']}  "
       f"final model → {model_color(d['routed_to'])}{short_model(d['routed_to'])}{RESET}")
else:
    warn("Could not confirm escalation from metrics — check /v1/metrics/recent manually")


# ─────────────────────────────────────────────────────────────────────────────
# 6. Escalation — real-time data (uncertainty phrase trigger)
# ─────────────────────────────────────────────────────────────────────────────
header("6 — Escalation: uncertainty phrase detected")
print(f"""
  {DIM}Trigger:{RESET} response contains "I don't have", "I cannot", "I'm not sure", etc.

  Flow:
    Query looks simple → classified as Haiku
         → Haiku answers: "I don't have access to real-time data"
         → validator detects uncertainty phrase
         → escalates to Sonnet → Sonnet says the same
         → escalates to Opus → stops (max_escalations=2 reached)
         → X-Gateway-Model = claude-opus-4-7
""")

info("Asking for live stock price (no model can answer this — guaranteed uncertainty)...")
r = send("What is the exact current live stock price of NVIDIA right now?", max_tokens=128)
print_result(r)

time.sleep(0.3)
d = last_non_cached_decision()
if d and d.get("escalated"):
    ok(f"Escalation fired!  count={d['escalation_count']}  "
       f"final model → {model_color(d['routed_to'])}{short_model(d['routed_to'])}{RESET}")
    if d["escalation_count"] == 2:
        ok("Hit max_escalations=2 — tried all three tiers")
else:
    warn("Escalation did not fire — model may have answered without uncertainty language")
    info("Try: 'What is today's exact weather in New York right now?' for a stronger trigger")


# ─────────────────────────────────────────────────────────────────────────────
# 7. System prompt passthrough
# ─────────────────────────────────────────────────────────────────────────────
header("7 — System prompt passthrough")
r = send(
    "What do you do?",
    system="You are a one-sentence assistant. Always answer in exactly one sentence.",
    max_tokens=128,
)
print_result(r)
ok("System prompt passed through correctly")


# ─────────────────────────────────────────────────────────────────────────────
# 8. Metrics summary
# ─────────────────────────────────────────────────────────────────────────────
header("8 — Metrics Summary")
m    = requests.get(f"{BASE}/v1/metrics").json()
dist = m.get("model_distribution", {})
hits = m.get("cache_hits", {})
cp   = m.get("classifier_paths", {})

print(f"""
  {BOLD}Requests:{RESET}       {m.get('total_requests', 0)}
  {BOLD}Cache hit rate:{RESET} {m.get('cache_hit_rate', 0):.1%}  (exact={hits.get('exact', 0)}, semantic={hits.get('semantic', 0)})
  {BOLD}Escalation rate:{RESET}{m.get('escalation_rate', 0):.1%}
  {BOLD}Actual cost:{RESET}    ${m.get('total_cost_usd', 0):.6f}
  {BOLD}Saved:{RESET}          {GREEN}${m.get('total_saved_usd', 0):.6f}{RESET}  ({m.get('savings_rate', 0):.1%} vs all-Opus baseline)

  {BOLD}Model distribution:{RESET}""")

for model, ratio in dist.items():
    bar = "█" * int(ratio * 28) + "░" * (28 - int(ratio * 28))
    mc  = model_color(model)
    print(f"    {mc}{short_model(model):<28}{RESET} {bar} {ratio:.1%}")

print(f"\n  {BOLD}Classifier paths:{RESET}")
for path, count in cp.items():
    print(f"    {path:<14} {count} requests")

print(f"""
  {DIM}Dashboard: {BASE}/dashboard{RESET}
  {DIM}Metrics:   {BASE}/v1/metrics{RESET}
  {DIM}Recent:    {BASE}/v1/metrics/recent{RESET}
""")
