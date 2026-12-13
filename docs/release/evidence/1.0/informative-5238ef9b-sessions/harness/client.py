"""Real sessions through the API: sign in, load the plan, opening turn, one answer."""
import asyncio, datetime, hashlib, json, os, secrets, sys, time, uuid
import httpx
BENCH = os.path.expanduser("~/bede-session-bench")
BASE = "http://127.0.0.1:18777"
ENV = dict(line.rstrip("\n").split("=", 1) for line in open(f"{BENCH}/bench.env"))
ENV = {k: v.strip("'") for k, v in ENV.items()}
STEPS = [(1, 1), (1, 2), (5, 10), (10, 10)]
ANSWER = "I think it is 12 because 3 groups of 4 is 12."


def seed():
    pins_path = f"{BENCH}/pins.json"
    notice = hashlib.sha256(open(os.path.expanduser("~/bede-1.0-src/homeschool-api/data/consent_notice.txt"), "rb").read()).hexdigest()
    names = [f"Sample{i}" for i in range(1, 11)]
    with httpx.Client(base_url=BASE, timeout=60) as api:
        r = api.post("/auth/login", json={"role": "parent", "credential": ENV["PARENT_PASSWORD"]})
        r.raise_for_status()
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        e = api.post("/auth/elevate", json={"password": ENV["PARENT_PASSWORD"]}, headers=h)
        print("elevate", e.status_code)
        cfgs = [{"student_name": n, "grade": "4", "grade_stage": "3-5", "subjects": ["mathematics"],
                 "voice_required": False} for n in names]
        r = api.post("/pod/configs", json={"configs": cfgs, "consent_notice_hash": notice}, headers=h)
        print("configs", r.status_code, r.text[:200])
        pins = {}
        for i, n in enumerate(names):
            pins[n] = "[sample PIN removed]"
            r = api.put(f"/pod/child-pins/{n}", json={"pin": pins[n]}, headers=h)
            if r.status_code != 204:
                print("pin", n, r.status_code, r.text[:150])
    json.dump(pins, open(pins_path, "w"))
    print("seeded", len(pins))


async def turn(http, h, config, history, text):
    body = {"session_config": config, "current_subject": "mathematics", "conversation_history": history[-6:],
            "child_message": text, "local_time_of_day": "morning", "local_date": datetime.date.today().isoformat(),
            "turn_id": "turn-" + secrets.token_hex(16), "session_id": None}
    t0, first, reply, tools, done = time.monotonic(), None, [], [], False
    try:
        async with http.stream("POST", "/tutor/chat", json=body, headers=h) as res:
            if res.status_code != 200:
                return {"status": res.status_code, "body": (await res.aread()).decode()[:300]}
            async for line in res.aiter_lines():
                if not line.startswith("data:"):
                    continue
                ev = json.loads(line[5:].strip())
                if ev.get("type") in ("text", "tool") and first is None:
                    first = time.monotonic() - t0
                if ev.get("type") == "text":
                    reply.append(ev.get("content", ""))
                elif ev.get("type") == "tool":
                    tools.append(ev.get("tool"))
                    reply.append(ev.get("content", ""))
                elif ev.get("type") == "done":
                    done = True
                    break
    except (httpx.HTTPError, ValueError) as exc:
        return {"error": f"{type(exc).__name__}: {exc}", "seconds_total": round(time.monotonic() - t0, 2)}
    return {"status": 200, "done": done, "first_s": round(first, 2) if first is not None else None,
            "seconds_total": round(time.monotonic() - t0, 2), "tools": tools, "reply": "".join(reply)}


async def session(name, pin, gate, out):
    async with httpx.AsyncClient(base_url=BASE, timeout=httpx.Timeout(3600, connect=10)) as http:
        t0 = time.monotonic()
        r = await http.post("/auth/login", json={"role": "child", "credential": pin, "student_name": name,
                                                 "device_id": str(uuid.uuid4())})
        if r.status_code != 200:
            out["error"] = f"login {r.status_code}: {r.text[:200]}"
            return
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        r = await http.get(f"/pod/configs/{name}", headers=h)
        if r.status_code != 200:
            out["error"] = f"config {r.status_code}"
            return
        config = r.json()
        out["sign_in_s"] = round(time.monotonic() - t0, 2)
        await gate.wait()
        first = await turn(http, h, config, [], "[START]")
        out["turns"].append(first)
        history = [{"role": "user", "content": "[START]"}, {"role": "assistant", "content": first.get("reply") or "..."}]
        out["turns"].append(await turn(http, h, config, history, ANSWER))


async def ladder(outdir, model):
    pins = json.load(open(f"{BENCH}/pins.json"))
    os.makedirs(outdir, exist_ok=True)
    report = {"model": model, "layer": "Bede API (development mode, no browser, no voice)", "steps": []}
    for children, sessions in STEPS:
        results = [{"child": f"Sample{i % children + 1}", "turns": []} for i in range(sessions)]
        gate = asyncio.Event()
        clock = time.monotonic()
        tasks = [asyncio.create_task(session(r["child"], pins[r["child"]], gate, r)) for r in results]
        await asyncio.sleep(3)
        gate.set()
        await asyncio.gather(*tasks)
        report["steps"].append({"children": children, "sessions": sessions,
                                "wall_seconds": round(time.monotonic() - clock, 1), "results": results})
        json.dump(report, open(f"{outdir}/ladder.json", "w"), indent=1)
        print(children, sessions, json.dumps([[t.get("first_s"), t.get("seconds_total")] for r in results for t in r["turns"]]), flush=True)


if sys.argv[1] == "seed":
    seed()
else:
    asyncio.run(ladder(sys.argv[2], sys.argv[3]))
