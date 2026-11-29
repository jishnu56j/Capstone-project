"""Measure availability of a chosen demo endpoint at a fixed request rate."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import time
from urllib.request import urlopen


def request(url):
    try:
        with urlopen(url, timeout=3) as response:
            return response.status == 200
    except OSError:
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--rate", type=int, default=50)
    parser.add_argument("--minimum", type=float, default=99.9)
    args = parser.parse_args()
    if args.rate < 1 or args.seconds < 1 or not 0 <= args.minimum <= 100:
        parser.error("Positive rate and duration and a percentage from 0 to 100 are required")
    total = args.rate * args.seconds
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=min(512, max(10, args.rate * 3))) as workers:
        results = []
        for index in range(total):
            time.sleep(max(0, started + index / args.rate - time.monotonic()))
            results.append(workers.submit(request, args.url))
        success = sum(result.result() for result in results)
    availability = 100 * success / total
    print(json.dumps({
        "requests": total,
        "successful": success,
        "failed": total - success,
        "target_requests_per_second": args.rate,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "availability_percent": round(availability, 4),
    }))
    return 0 if availability >= args.minimum else 1


if __name__ == "__main__":
    raise SystemExit(main())
