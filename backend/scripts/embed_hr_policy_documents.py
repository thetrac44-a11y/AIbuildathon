"""Safe, resumable CLI for inspecting and embedding public.hr_attendance_copilot_documents.

Usage (from backend/):
  # 1. Read-only verification after running UPLOAD_SUPABASE_HR.sql on Supabase:
  python scripts/embed_hr_policy_documents.py --inspect

  # 2. Dry-run (lists NULL chunks without calling Gemini API or updating DB):
  python scripts/embed_hr_policy_documents.py --dry-run

  # 3. Execute resumable embedding (ONLY WHERE embedding IS NULL, output_dimensionality=768):
  python scripts/embed_hr_policy_documents.py --batch-size 10 --delay 0.15
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.connection import get_connection
from app.services.hr_policy_rag_service import (
    embed_missing_hr_policy_chunks,
    inspect_hr_policy_store,
)
from app.services.rag_embeddings import (
    EmbeddingDimensionMismatchError,
    EmbeddingProviderError,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect or safely embed NULL chunks in public.hr_attendance_copilot_documents (768-d)."
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Read-only inspection of pgvector, table, chunks, vector(768), and match function.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report chunks with embedding IS NULL without calling Gemini API or writing to DB.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="Batch grouping size for resumable embedding (default: 10).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional maximum number of NULL chunks to embed in this run.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.1,
        help="Optional pause in seconds between chunks to avoid API rate limits (default: 0.1).",
    )
    args = parser.parse_args()

    conn = get_connection()
    try:
        if args.inspect:
            report = inspect_hr_policy_store(conn)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0

        result = embed_missing_hr_policy_chunks(
            conn,
            batch_size=args.batch_size,
            limit=args.limit,
            dry_run=args.dry_run,
            delay_seconds=args.delay,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if int(result.get("failed_count", 0)) == 0 else 2
    except EmbeddingDimensionMismatchError as exc:
        print(f"[DIMENSION MISMATCH] {exc}", file=sys.stderr)
        return 3
    except EmbeddingProviderError as exc:
        print(f"[EMBEDDING ERROR] {exc}", file=sys.stderr)
        return 4
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
