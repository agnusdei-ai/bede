import json, os, statistics as st, collections
rows = json.load(open(os.path.expanduser("~/Bede-Acceptance/tool-optimization/results.json")))
for arm in dict.fromkeys(r["arm"] for r in rows):
    rs = [r for r in rows if r["arm"] == arm]
    firsts = sorted(r["first_s"] for r in rs if r["first_s"])
    cut = sum(any(s[0] == "max_tokens" for s in (r["stops"] or [])) for r in rs)
    print(f"{arm:28} n={len(rs)} ok={sum(r['ok'] for r in rs)} empty={sum(r['empty'] for r in rs)} cut={cut} err={sum(bool(r['error']) for r in rs)} tools_sent={sorted({r['tools_sent'] for r in rs if r['tools_sent']})} median_first={st.median(firsts):.1f}s max={firsts[-1]:.1f}s")
    print("    per case:", {c: f"{sum(r['ok'] for r in rs if r['case']==c)}/{sum(r['case']==c for r in rs)} {st.median([r['first_s'] or 0 for r in rs if r['case']==c]):.1f}s" for c in dict.fromkeys(r["case"] for r in rs)})
    print("    tools used:", dict(collections.Counter(u for r in rs for u in r["used"])))
