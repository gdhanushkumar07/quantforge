import re

from offline import evidence


def evaluate_cases(ask, plan):
    rows = []
    for case in plan.get("cases", []):
        profile, source = evidence(plan, case["question"])
        reply = ask(profile, case["question"])

        def normalize(x):
            return " ".join(re.findall(r"\w+", x.casefold()))

        text = " " + normalize(reply["answer"]) + " "
        wanted = normalize(case["expected"])
        reject = normalize(case.get("avoid", ""))
        passed = bool(
            wanted and " " + wanted + " " in text and (not reject or " " + reject + " " not in text)
        )
        rows.append(dict(**case, **reply, source=source, passed=passed))
    return rows


def score(plan, report):
    rows = report.get("tests") or ([report["custom"]] if report.get("custom") else report["checks"])
    return dict(
        passed=sum(x["passed"] for x in rows),
        total=len(rows),
        percent=round(100 * sum(x["passed"] for x in rows) / len(rows), 1),
        basis="requirements" if plan.get("cases") or plan.get("test_question") else "winter examples",
    )


def select(plan, results):
    viable = []
    for preset, m in results.items():
        if "score" not in m:
            return preset if not plan.get("test_question") or m["custom"]["passed"] else None
        if (
            m["bytes"] > plan["disk"] * 1e9
            or m["bytes"] + plan["kv_bytes"] + 2600000000 > plan["ram"] * 1e9
        ):
            continue
        if m["score"]["basis"] == "requirements" and m["score"]["percent"] < plan.get("minimum", 100):
            continue
        viable.append((m["bytes"], preset))
    return min(viable)[1] if viable else None


def diagnose(plan, results):
    best = select(plan, results)
    if best:
        return best, f"{best} is the smallest measured fit meeting the configured gate."
    source = next(iter(results.values()))["baseline"]["score"]
    if source["percent"] < plan.get("minimum", 100):
        return (
            None,
            "The original also missed your target. Check reference passages and expected phrases, or change the base model.",
        )
    return (
        None,
        "Check the measured size and missed answers. Compare higher precision or free more disk space.",
    )
