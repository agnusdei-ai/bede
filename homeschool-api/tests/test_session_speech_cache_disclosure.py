"""
Lines Bede has spoken are kept in the browser's memory for the session
(owner ruling 2026-12-11). The pages that tell visitors what is kept must say
so, in both languages, and the cache must be the memory-only thing they say.
"""
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _text(path):
    return (REPO / path).read_text(encoding="utf-8")


def test_both_demo_privacy_notices_say_spoken_lines_are_kept_in_memory_only():
    en = _text("demo/public/privacy.html")
    es = _text("demo/public/privacy.es.html")
    assert "kept in your browser's memory only" in en and "never saved to your device or sent anywhere" in en
    assert "solo en la memoria de tu navegador" in es and "nunca se guardan en tu dispositivo" in es


def test_the_public_privacy_page_says_memory_is_not_storage():
    assert "held in your browser's memory (not storage)" in _text("site/privacy/index.html")


def test_the_cache_in_both_apps_names_no_storage_and_no_network():
    import re
    for path in ("homeschool-tutor/src/utils/speechCache.ts", "demo/src/speechCache.ts"):
        code = re.sub(r"/\*.*?\*/", "", _text(path), flags=re.S)
        code = re.sub(r"//.*", "", code)
        for word in ("localStorage", "sessionStorage", "indexedDB", "caches.", "serviceWorker", "fetch(", "sendBeacon"):
            assert word not in code, f"{path} names {word}"
