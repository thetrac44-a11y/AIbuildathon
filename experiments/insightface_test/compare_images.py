"""Compare embeddings from two existing still images without identity claims."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

from model_utils import MODEL_NAME, PROVIDER, load_analysis, read_image, valid_embedding


def one_embedding(app: object, image_path: Path) -> np.ndarray:
    image = read_image(image_path)
    faces = app.get(image)
    if len(faces) != 1:
        raise ValueError(
            f"{image_path}: phát hiện {len(faces)} khuôn mặt; hãy dùng ảnh có đúng một khuôn mặt."
        )
    return valid_embedding(faces[0])


def main() -> int:
    parser = argparse.ArgumentParser(description="Tính cosine similarity giữa hai ảnh tĩnh.")
    parser.add_argument("--image1", required=True, type=Path)
    parser.add_argument("--image2", required=True, type=Path)
    args = parser.parse_args()

    try:
        app, _ = load_analysis()
        emb1 = one_embedding(app, args.image1)
        emb2 = one_embedding(app, args.image2)
        if emb1.shape != emb2.shape:
            raise ValueError(f"Kích thước embedding khác nhau: {emb1.size} và {emb2.size}.")
        norm1 = emb1 / np.linalg.norm(emb1)
        norm2 = emb2 / np.linalg.norm(emb2)
        similarity = float(np.clip(np.dot(norm1, norm2), -1.0, 1.0))

        print("FACE COMPARISON TEST")
        print("-------------------------")
        print(f"Model: {MODEL_NAME}")
        print(f"Provider: {PROVIDER}")
        print(f"Image 1: {args.image1}")
        print(f"Image 2: {args.image2}")
        print(f"Embedding Dimension: {emb1.size}")
        print(f"Cosine Similarity: {similarity:.6f}")
        print("Điểm này chỉ để quan sát; không dùng làm kết luận danh tính.")
        return 0
    except (FileNotFoundError, ValueError, RuntimeError, OSError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
