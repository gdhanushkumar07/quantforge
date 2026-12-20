import hashlib
import json
import os
import time
from pathlib import Path

PROMPTS = 24
BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR if (BASE_DIR / "config").exists() else BASE_DIR.parent
PRICES = ROOT_DIR / "config" / "prices.json"


def price_hash():
    return hashlib.sha256(
        json.dumps(json.loads(PRICES.read_text()), sort_keys=True).encode()
    ).hexdigest()


def estimate(host=True, reuse=False):
    prices = json.loads(PRICES.read_text())
    build = 0 if reuse else 1
    previews = (PROMPTS + 1) if host else 0
    units = dict(
        lambda_gb_s=prices["build_memory_mb"] * 620 * build // 1024
        + prices["infer_memory_mb"] * 110 * previews // 1024
        + 200,
        lambda_extra_gb_s=6 * 620 * build + 2 * 110 * previews,
        lambda_call=build + previews + 500,
        s3_gb_month=1,
        ecr_gb_month=1,
        egress_gb=6,
        s3_put=6,
        s3_get=20,
        http_call=500,
        ddb_write_unit=100000,
        ddb_read_unit=100000,
        log_gb=1,
    )
    subtotal = sum(prices[k] * v for k, v in units.items())
    return dict(
        illustrative_micro_usd=(subtotal + 999) // 1000,
        reserve_micro_usd=(subtotal * 13 + 9999) // 10000,
        eligible=(
            prices["coverage_complete"]
            and prices["verified_until"] > time.time()
            or os.getenv("REVIEWED_PRICE_HASH") == price_hash()
            and int(os.getenv("PRICES_UNTIL", "0")) > time.time()
        )
        and prices["region"] == os.getenv("AWS_REGION"),
    )
