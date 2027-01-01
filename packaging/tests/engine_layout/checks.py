"""Run inside the API's place on Bede's real network layout. Prints PASS or
FAIL for each line and exits 1 on any FAIL."""
import os
import socket
import sys
import urllib.request

bad = 0


def check(what, passed):
    global bad
    bad += not passed
    print(("PASS  " if passed else "FAIL  ") + what)


def reaches(host, port):
    try:
        socket.create_connection((host, port), 5).close()
        return True
    except OSError:
        return False


def fetch(url):
    # urllib reads HTTP_PROXY, as Bede's own clients do.
    try:
        return urllib.request.urlopen(url, timeout=10).read().decode()
    except OSError as exc:
        return f"refused ({type(exc).__name__})"


check("the app cannot reach the internet by itself", not reaches("1.1.1.1", 443))
check("the app reaches its database", reaches("db", 5432))
check("the app is told to use the gate", os.environ.get("HTTP_PROXY") == "http://egress:3128")
answer = fetch("http://host.docker.internal:11434/")
check(f"the app reaches the model on this computer through the gate ({answer[:40]!r})", "model" in answer)
check("the gate refuses anywhere else", fetch("http://example.com/").startswith("refused"))
sys.exit(1 if bad else 0)
