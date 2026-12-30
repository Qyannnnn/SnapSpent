#!/usr/bin/env python3
"""Load test for the scale-out / scale-in tests (T3, T4).

Posts a receipt image to /loadtest/ocr through the ALB from several threads. Every
request runs real Tesseract OCR on whichever instance the ALB picks, so CPU rises
across the Auto Scaling group until the target-tracking policy adds instances.
Nothing is written to S3 or RDS.

    python3 loadtest/loadtest.py --url http://<alb-dns> --token <LOADTEST_TOKEN> \
        --threads 8 --minutes 12 --csv results.csv

Every 30 s it prints requests/s, latency percentiles, errors, and which instances
(and AZs) answered, so you can watch new instances join. Uses only the standard library.
"""
import argparse
import csv
import json
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter
from pathlib import Path

lock = threading.Lock()
results = []          # (t_end, latency_ms, status, instance, az)
stop = threading.Event()


def multipart(image, name="receipt.png"):
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"receipt\"; filename=\"{name}\"\r\n"
            f"Content-Type: image/png\r\n\r\n").encode() + image + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def worker(url, token, body, ctype, timeout):
    while not stop.is_set():
        start = time.perf_counter()
        status, instance, az = 0, "-", "-"
        try:
            req = urllib.request.Request(url, data=body, method="POST",
                                         headers={"Content-Type": ctype, "X-Test-Token": token})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = resp.status
                data = json.loads(resp.read())
                instance, az = data.get("instance", "-"), data.get("az", "-")
        except urllib.error.HTTPError as exc:
            status = exc.code
        except Exception:
            status = 0            # timeout / connection error
        latency = (time.perf_counter() - start) * 1000
        with lock:
            results.append((time.time(), latency, status, instance, az))


def report(since, label):
    with lock:
        window = [r for r in results if r[0] >= since]
    if not window:
        print(f"[{label}] no responses yet")
        return
    ok = [r for r in window if r[2] == 200]
    lat = sorted(r[1] for r in ok) or [0]
    p95 = lat[min(len(lat) - 1, int(len(lat) * 0.95))]
    hosts = Counter(f"{r[3]}({r[4][-2:]})" for r in ok)
    errors = Counter(r[2] for r in window if r[2] != 200)
    span = max(1.0, window[-1][0] - window[0][0])
    print(f"[{label}] {len(window) / span:5.1f} req/s  ok={len(ok)}  errors={dict(errors) or 0}  "
          f"p50={statistics.median(lat):.0f}ms p95={p95:.0f}ms  instances={len(hosts)} {dict(hosts)}")
    sys.stdout.flush()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True, help="ALB base URL, e.g. http://expense-alb-....elb.amazonaws.com")
    ap.add_argument("--token", required=True, help="LOADTEST_TOKEN from SSM")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--minutes", type=float, default=12)
    ap.add_argument("--image", default=str(Path(__file__).with_name("sample_receipt.png")))
    ap.add_argument("--timeout", type=float, default=60)
    ap.add_argument("--csv", help="write every request to this CSV file (evidence for the report)")
    args = ap.parse_args()

    body, ctype = multipart(Path(args.image).read_bytes())
    url = args.url.rstrip("/") + "/loadtest/ocr"
    print(f"Load test: {args.threads} threads for {args.minutes} min -> {url}")
    threads = [threading.Thread(target=worker, args=(url, args.token, body, ctype, args.timeout), daemon=True)
               for _ in range(args.threads)]
    begin = time.time()
    for t in threads:
        t.start()
    try:
        last = begin
        while time.time() - begin < args.minutes * 60:
            time.sleep(30)
            report(last, time.strftime("%H:%M:%S"))
            last = time.time()
    except KeyboardInterrupt:
        print("Stopping early...")
    stop.set()
    for t in threads:
        t.join(timeout=args.timeout)

    print("\n=== Summary ===")
    report(begin, "total")
    total = len(results)
    failed = sum(1 for r in results if r[2] != 200)
    print(f"requests={total} failed={failed} ({(failed / total * 100 if total else 0):.2f}%)")
    if args.csv:
        with open(args.csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["unix_time", "latency_ms", "status", "instance", "az"])
            w.writerows((f"{t:.3f}", f"{l:.1f}", s, i, a) for t, l, s, i, a in results)
        print(f"wrote {args.csv}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
