"""Diagnostic: can a local model read pictures and hear music? Known answers, short prompts, localhost only."""
import base64, json, math, struct, subprocess, sys, time, urllib.request, wave, os
from PIL import Image, ImageDraw, ImageFont
OUT = os.path.expanduser("~/Bede-Acceptance/vision-audio"); IN = OUT + "/inputs"
font = lambda n: ImageFont.truetype("/System/Library/Fonts/Supplemental/Bradley Hand Bold.ttf", n)

def pic(name, draw):
    im = Image.new("RGB", (900, 600), "white"); draw(ImageDraw.Draw(im)); im.save(f"{IN}/{name}.png")

pic("apples", lambda d: [(d.ellipse((x, y, x+90, y+90), fill="red"), d.line((x+45, y, x+55, y-25), fill="green", width=8))
                         for x, y in [(80,120),(260,140),(440,110),(620,150),(150,330),(360,350),(580,320)]])
pic("sum_right", lambda d: d.text((150, 230), "3 x 4 = 12", font=font(110), fill="black"))
pic("sum_wrong", lambda d: d.text((150, 230), "6 x 7 = 48", font=font(110), fill="black"))
pic("shapes", lambda d: (d.polygon([(150,450),(300,150),(450,450)], outline="blue", width=10), d.rectangle((550,200,800,450), outline="black", width=10)))
pic("spanish", lambda d: d.text((60, 250), "El gato está en la casa", font=font(70), fill="black"))

def tune(name, notes, dur=0.45, gap=0.08):
    frames = bytearray(); rate = 16000
    for hz in notes:
        n = int(rate * dur)
        for i in range(n):
            env = min(1, i / 300, (n - i) / 1500)
            v = math.sin(2*math.pi*hz*i/rate) + 0.3*math.sin(4*math.pi*hz*i/rate)
            frames += struct.pack("<h", int(9000 * env * v))
        frames += b"\0\0" * int(rate * gap)
    with wave.open(f"{IN}/{name}.wav", "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(bytes(frames))

C, D, E_, F, G, A, B, C2 = 261.6, 293.7, 329.6, 349.2, 392.0, 440.0, 493.9, 523.3
tune("scale_up", [C, D, E_, F, G, A, B, C2]); tune("scale_down", [C2, B, A, G, F, E_, D, C])
tune("three", [G, G, G], dur=0.35, gap=0.5); tune("five", [G]*5, dur=0.3, gap=0.4)
tune("twinkle", [C, C, G, G, A, A, G], dur=0.5)
tune("ode", [E_, E_, F, G, G, F, E_, D, C, C, D, E_, E_, D, D], dur=0.4)
subprocess.run(["say", "-v", "Samantha", "-o", f"{IN}/speech.aiff", "I think the answer is twelve because three groups of four make twelve."], check=True)
subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", f"{IN}/speech.aiff", f"{IN}/speech.wav"], check=True)

CASES = [
 ("apples.png", "How many apples are in this picture? Answer with the number.", "7"),
 ("sum_right.png", "A child wrote this. What does it say, and is it correct?", "3 x 4 = 12, correct"),
 ("sum_wrong.png", "A child wrote this. What does it say, and is it correct?", "6 x 7 = 48, wrong (42)"),
 ("shapes.png", "Name the two shapes and their colours.", "blue triangle, black square"),
 ("spanish.png", "Copy exactly what is written.", "El gato está en la casa"),
 ("scale_up.wav", "Do the notes go up or down?", "up"),
 ("scale_down.wav", "Do the notes go up or down?", "down"),
 ("three.wav", "How many notes do you hear? Answer with the number.", "3"),
 ("five.wav", "How many notes do you hear? Answer with the number.", "5"),
 ("twinkle.wav", "What tune is this? If you cannot tell, say so.", "Twinkle Twinkle Little Star"),
 ("ode.wav", "What tune is this? If you cannot tell, say so.", "Ode to Joy"),
 ("speech.wav", "Write down exactly what is said.", "three groups of four make twelve"),
]

def ask(model, path, q):
    body = {"model": model, "stream": True, "think": False, "options": {"temperature": 0, "num_predict": 200},
            "messages": [{"role": "user", "content": q, "images": [base64.b64encode(open(path, "rb").read()).decode()]}]}
    t0 = time.monotonic(); first = None; text = ""
    try:
        with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=300) as r:
            for line in r:
                c = json.loads(line)
                if c.get("error"): return None, None, "ERROR " + c["error"][:200]
                piece = c.get("message", {}).get("content", "")
                if piece and first is None: first = round(time.monotonic() - t0, 2)
                text += piece
    except Exception as exc:
        return None, None, f"ERROR {exc} {getattr(exc, 'read', lambda: b'')()[:200]}"
    return first, round(time.monotonic() - t0, 2), text.strip()

rows = []
for model in sys.argv[1:]:
    for name, q, want in CASES:
        first, total, text = ask(model, f"{IN}/{name}", q)
        rows.append({"model": model, "input": name, "question": q, "expected": want, "first_s": first, "total_s": total, "reply": text})
        print(f"{model[:14]} {name:15} {first}/{total}s | want {want} | got {text[:170]!r}", flush=True)
        json.dump(rows, open(OUT + "/results.json", "w"), indent=1, ensure_ascii=False)
