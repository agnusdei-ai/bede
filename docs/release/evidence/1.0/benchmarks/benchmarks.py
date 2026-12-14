import json, pathlib, re, statistics as st, hashlib, platform
H = pathlib.Path.home(); REPO = H/"Projects/Code/bede"; EV = REPO/"docs/release/evidence/1.0"
OUT = EV/"benchmarks"; OUT.mkdir(exist_ok=True)
def scrub(t):
    t = t.replace(str(H), "~")
    for n in {platform.node(), platform.node().split(".")[0]}:
        if n: t = t.replace(n, "test-mac")
    return t.replace(H.name, "user")
def f(v, d=1): return "-" if v is None else f"{v:.{d}f}"
def med(a, d=1):
    a = [x for x in a if x is not None]
    return f(st.median(a), d) if a else "-"
SETS = [("Run 1, `eb72ded8` (official)", sorted(EV.glob("run1-eb72ded8/*/report.json"))),
        ("`5238ef9b` (informative)", sorted(EV.glob("informative-5238ef9b/*/report.json"))),
        ("Qwen (informative)", sorted(EV.glob("informative-qwen3.8-27b/*/check-*.json")))]
summary, detail = [], []
for label, files in SETS:
    detail += [f"\n### {label}\n", "| Model | Reasoning | Case | Turn | Prompt tokens | Prompt tok/s | Reply tok/s | First word s | Total s | Memory GB |", "|---|---|---|---|---|---|---|---|---|---|"]
    for p in files:
        off = "off" if "nothink" in p.parent.name else "default"
        for m in json.loads(p.read_text())["models"]:
            cases = m.get("cases") or []
            for c in cases:
                mem = (c.get("where_it_runs") or {}).get("memory_gb")
                for key, turn in (("first_turn", "first"), ("follow_up", "follow-up")):
                    r = c.get(key) or {}
                    pt = r.get("prompt_tokens_per_second")
                    shown = "cached" if (turn == "follow-up" or (pt or 0) > 10000) else f(pt)
                    detail.append(f"| `{m['model']}` | {off} | {c['case']} | {turn} | {r.get('prompt_tokens_read','-')} | {shown} | {f(r.get('reply_tokens_per_second'))} | {f(r.get('seconds_to_first_word'),2)} | {f(r.get('seconds_total'),2)} | {f(mem)} |")
            if not cases: continue
            ft = [c.get("first_turn") or {} for c in cases]; fu = [c.get("follow_up") or {} for c in cases]
            cold = [r.get("prompt_tokens_per_second") for r in ft if (r.get("prompt_tokens_per_second") or 0) <= 10000]
            fw = [r.get("seconds_to_first_word") for r, in zip(ft) if (r.get("prompt_tokens_per_second") or 0) <= 10000]
            summary.append(f"| `{m['model']}` | {label} | {off} | {med(cold,0)} | {med([r.get('reply_tokens_per_second') for r in ft+fu])} | {med(fw)} ({sum(x is not None for x in fw)} of {len(fw)}) | {med([r.get('seconds_to_first_word') for r in fu])} ({sum(r.get('seconds_to_first_word') is not None for r in fu)} of {len(fu)}) | {med([(c.get('where_it_runs') or {}).get('memory_gb') for c in cases])} |")
# server logs
KEEP = re.compile(r'llama_kv_cache: size|llama_kv_cache_iswa: creating|msg="template selection"|starting mlx runner|msg="cache (hit|miss)"|speculative decode stats|prompt eval time|^\s*eval time|forcing full prompt|sim_best')
LOGS = [("app-server-morning", EV/"informative-5238ef9b/ollama-serve.log"), ("app-server-afternoon", H/".ollama/logs/server.log"), ("qwen-blocked-server", EV/"informative-qwen3.8-27b/serve.log")]
kv, stats = {}, {}
for name, path in LOGS:
    lines = [l for l in path.read_text(errors="replace").splitlines() if KEEP.search(l)]
    (OUT/f"cache-lines-{name}.log").write_text(scrub("\n".join(l[:400] for l in lines)) + "\n")
    cur, pend = None, []
    def S(m): return stats.setdefault(m, dict(full=0, lcp=0, hit=[], miss=0, acc=[]))
    for l in lines:
        m = re.search(r'msg="template selection" model=(\S+)|starting mlx runner subprocess" model=(\S+)', l)
        if m:
            cur = (m[1] or m[2]).split("/")[-1].replace("-bede-ctx32k", "").removesuffix(":latest")
            if pend: kv[cur] = pend; pend = []
            continue
        m = re.search(r'llama_kv_cache: size =\s+([\d.]+) MiB \(\s*(\d+) cells,\s+(\d+) layers', l)
        if m: pend.append((float(m[1]), int(m[2]), int(m[3]))); continue
        if not cur: continue
        if "forcing full prompt" in l: S(cur)["full"] += 1
        elif "sim_best" in l: S(cur)["lcp"] += 1
        elif 'msg="cache hit"' in l:
            g = re.search(r"total=(\d+) matched=\d+ cached=(\d+)", l); S(cur)["hit"].append((int(g[1]), int(g[2])))
        elif 'msg="cache miss"' in l: S(cur)["miss"] += 1
        elif "speculative decode" in l: S(cur)["acc"].append(float(re.search(r"acceptance=([\d.]+)", l)[1]))
kvt = ["| Model | KV buffers (MiB, cells, layers) | Total MiB |", "|---|---|---|"]
for m, v in sorted(kv.items()):
    kvt.append(f"| `{m}` | " + "; ".join(f"{a:.0f} ({b}, {c})" for a, b, c in v) + f" | {sum(a for a,_,_ in v):.0f} |")
ct = ["| Model | Forced full re-reads | Slot reuse by common prefix | Cache hits (share of prompt reused, median) | Cache misses | Speculative acceptance, median |", "|---|---|---|---|---|---|"]
for m, s in sorted(stats.items()):
    hit = f"{len(s['hit'])} ({100*st.median([c/t for t,c in s['hit']]):.0f}%)" if s["hit"] else "-"
    mlx = bool(s["hit"] or s["miss"])
    ct.append(f"| `{m}` | {'-' if mlx else s['full']} | {'-' if mlx else s['lcp']} | {hit} | {s['miss'] if mlx else '-'} | {f(st.median(s['acc']),2) if s['acc'] else '-'} |")
doc = f"""# Local model benchmarks for Bede 1.0 (2026-12-13)

One Mac mini (Apple M4 Pro, 48 GB, macOS 26.7.1), Ollama 0.40.22, context 32768, one request at a time.
These are measurements on one machine, mostly one pass each. They are not a general ranking of the models,
and no 32 GB or smaller Mac was tested. Only the `eb72ded8` rows are official Run 1 results.

## Speed by model

Medians. "Prompt tok/s" and first-turn "first word" use only first turns that read the prompt from cold.
Brackets give how many turns showed any first word; replies with nothing visible have none.

| Model | Set | Reasoning | Prompt tok/s | Reply tok/s | First turn: first word s | Follow-up: first word s | Memory GB |
|---|---|---|---|---|---|---|---|
""" + "\n".join(summary) + """

"Memory GB" is what Ollama reported for the loaded model. The figures for the two `gemma4` QAT models (0.4 and
1.0 GB) are smaller than such models can be and should not be used to size a machine.

## KV cache size

Read from the llama.cpp load lines at 32768 context. A dash or a missing model means the server did not log it
(models run on the MLX engine log prefix-cache hits instead).

""" + "\n".join(kvt) + """

## Prompt cache reuse

Counted from the server logs across every test that ran that day (benchmarks, tool tests, sessions), each line
credited to the most recently loaded model, so treat the counts as approximate. They are not comparable between
models, which got different numbers of requests.

""" + "\n".join(ct) + """

- "Forced full re-reads" is llama.cpp logging that it could not reuse the cached prompt and processed all of it
  again (its message points at sliding-window or hybrid memory). This is a likely reason for some slow follow-up
  turns; it was not isolated by a controlled test.
- "Slot reuse by common prefix" means the server picked a slot with a matching start; it does not show how many
  tokens were actually reused.

## Every measured turn

"cached" marks a prompt rate that reflects reused tokens rather than reading speed.
""" + "\n".join(detail) + """

## Not measured

- Concurrent load beyond the session ladder in the release record (its timings are not tokens per second).
- Power, thermals and sustained throughput. KV cache quantization or other server settings: none were changed.
- `qwen3.8:27b` with six tools instead of 29: not run.

The numbers above come from the `report.json` files and filtered server log lines in the folders beside this one.
"""
(OUT/"BENCHMARKS.md").write_text(scrub(doc))
(OUT/"benchmarks.py").write_text(pathlib.Path(__file__).read_text())
(OUT/"SHA256SUMS").write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in sorted(OUT.iterdir()) if p.name != "SHA256SUMS"))
