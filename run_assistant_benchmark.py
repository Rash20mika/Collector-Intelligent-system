"""Run the standard-query benchmark and save per-response evaluation scores."""

import argparse
import csv
import os
import sys
import tempfile
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import incident_dashboard
import web_app


ROOT = Path(__file__).resolve().parent
QUERY_PATH = ROOT / "assistant_benchmark_queries.txt"
RESULTS_PATH = web_app.ASSISTANT_BENCHMARK_RESULTS_PATH
RESULT_FIELDS = [
    "query",
    "status",
    "accuracy",
    "relevance",
    "hallucination_rate",
    "precision",
    "recall",
    "error",
]


def _benchmark_metrics(row):
    factual_claims = int(row["factual_claims"] or 0)
    unsupported_claims = int(row["unsupported_claims"] or 0)
    supported_claims = factual_claims - unsupported_claims
    missing_claims = row["missing_claims"]
    recall_denominator = (
        supported_claims + int(missing_claims)
        if missing_claims is not None else 0
    )
    return {
        "accuracy": round(float(row["accuracy_score"]), 1),
        "relevance": round(float(row["relevance_score"]), 1),
        "hallucination_rate": (
            round(unsupported_claims / factual_claims * 100, 1)
            if factual_claims else ""
        ),
        "precision": (
            round(supported_claims / factual_claims * 100, 1)
            if factual_claims else ""
        ),
        "recall": (
            round(supported_claims / recall_denominator * 100, 1)
            if recall_denominator else ""
        ),
    }


def _load_queries():
    queries = [
        line.strip()
        for line in QUERY_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not 20 <= len(queries) <= 25:
        raise ValueError("The benchmark query file must contain 20 to 25 questions.")
    return queries


def _district_for_query(query):
    query_lower = query.lower()
    if "chennai" in query_lower:
        return "Chennai"
    if "madurai" in query_lower:
        return "Madurai"
    return None


def _read_existing_results():
    if not RESULTS_PATH.is_file():
        return {}
    with RESULTS_PATH.open(encoding="utf-8-sig", newline="") as result_file:
        return {
            row["query"]: row
            for row in csv.DictReader(result_file)
            if row.get("query")
        }


def _write_results(queries, results):
    with RESULTS_PATH.open("w", encoding="utf-8", newline="") as result_file:
        writer = csv.DictWriter(result_file, fieldnames=RESULT_FIELDS)
        writer.writeheader()
        for query in queries:
            if query in results:
                writer.writerow(results[query])


def run_benchmark(retry_failed=False):
    api_key = (os.getenv("GROQ_API_KEY") or "").strip()
    if not api_key or api_key.startswith("PASTE_YOUR"):
        raise RuntimeError("GROQ_API_KEY is not configured for the benchmark.")

    queries = _load_queries()
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    results = _read_existing_results() if retry_failed else {}

    with tempfile.TemporaryDirectory(prefix="assistant-benchmark-") as temp_dir:
        evaluator_db = Path(temp_dir) / "evaluations.sqlite3"
        for index, query in enumerate(queries, start=1):
            previous = results.get(query)
            if retry_failed and previous and previous.get("status") == "scored":
                print(f"[{index}/{len(queries)}] Already scored; skipping.", flush=True)
                continue
            print(f"[{index}/{len(queries)}] {query}", flush=True)
            captured = {}

            def capture_evaluation(_collector_id, _query, answer, evidence, model):
                captured.update(
                    answer=answer,
                    evidence=evidence,
                    model=model,
                )
                return 0

            try:
                with patch.object(
                    web_app,
                    "_queue_assistant_evaluation",
                    side_effect=capture_evaluation,
                ):
                    web_app._chat_response(
                        {
                            "question": query,
                            "district": _district_for_query(query),
                        },
                        collector_id=1,
                    )
                if not captured:
                    raise RuntimeError(
                        "The assistant did not provide evaluation evidence."
                    )

                with patch.object(web_app, "DATABASE_PATH", evaluator_db):
                    incident_dashboard.initialize_database(str(evaluator_db))
                    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    with closing(
                        incident_dashboard.connect_database(str(evaluator_db))
                    ) as connection, connection:
                        cursor = connection.execute(
                            """
                            INSERT INTO assistant_answer_evaluations
                                (collector_id, status, evaluator_model, created_at)
                            VALUES (1, 'pending', ?, ?)
                            """,
                            (captured["model"], created_at),
                        )
                        evaluation_id = int(cursor.lastrowid)

                    web_app._run_assistant_evaluation(
                        evaluation_id,
                        query,
                        captured["answer"],
                        captured["evidence"],
                        captured["model"],
                    )
                    with closing(
                        incident_dashboard.connect_database(str(evaluator_db))
                    ) as connection:
                        evaluation = connection.execute(
                            """
                            SELECT status, accuracy_score, relevance_score,
                                   factual_claims, unsupported_claims, missing_claims
                            FROM assistant_answer_evaluations WHERE id = ?
                            """,
                            (evaluation_id,),
                        ).fetchone()

                if evaluation is None or evaluation["status"] != "scored":
                    result_row = {
                        "query": query,
                        "status": "failed",
                        "error": "evaluation_failed",
                    }
                else:
                    result_row = {
                        "query": query,
                        "status": "scored",
                        **_benchmark_metrics(evaluation),
                        "error": "",
                    }
            except Exception as exc:
                result_row = {
                    "query": query,
                    "status": "failed",
                    "error": type(exc).__name__,
                }
                print(
                    f"Query {index} failed: {type(exc).__name__}",
                    file=sys.stderr,
                    flush=True,
                )

            results[query] = result_row
            _write_results(queries, results)
            if index < len(queries):
                time.sleep(1)

    print(f"Saved per-response metrics to {RESULTS_PATH}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Keep scored results and retry only queries without a score.",
    )
    arguments = parser.parse_args()
    try:
        run_benchmark(retry_failed=arguments.retry_failed)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Benchmark could not run: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
