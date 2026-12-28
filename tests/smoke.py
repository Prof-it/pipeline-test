"""Test a RUNNING service over HTTP. The same file tests the container and each deployment.

Usage: smoke.py BASE_URL EXPECTED_RELEASE
"""
import json
import sys
import time
import urllib.error
import urllib.request

base, expected_release = sys.argv[1].rstrip("/"), sys.argv[2]


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method)
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def check(name, actual, expected):
    ok = actual == expected
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f": expected {expected!r}, got {actual!r}"))
    if not ok:
        sys.exit(1)


for attempt in range(20):  # a started container is not yet a ready service
    try:
        status, health = call("GET", "/health")
        break
    except (OSError, ValueError):
        time.sleep(0.5)
else:
    print(f"FAIL service at {base} did not answer")
    sys.exit(1)

check("health answers 200", status, 200)
check("expected release is running", health["release"], expected_release)
check("catalogue lists three books", len(call("GET", "/books")[1]), 3)
order = {"book": "b1", "reader": "smoke-test"}
check("a book can be reserved", call("POST", "/reservations", order)[0], 201)
check("a second reservation is refused", call("POST", "/reservations", order)[0], 409)
check("the reservation can be cancelled", call("DELETE", "/reservations", order)[0], 200)
