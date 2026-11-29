"""Detect faces and inspect embeddings in one existing still image."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

def main() -> int:
    # Keep experiment-only dependencies out of the HR project's pytest collection.
    import cv2

    from model_utils import EXPERIMENT_DIR, MODEL_NAME, PROVIDER, load_analysis, read_image, valid_embedding

    parser = argparse.ArgumentParser(description="Thử InsightFace trên một ảnh tĩnh có sẵn.")
    parser.add_argument("--image", required=True, type=Path, help="Đường dẫn ảnh JPG/PNG")
    args = parser.parse_args()

    try:
        image = read_image(args.image)
        app, model_files = load_analysis()
        faces = app.get(image)

        print("INSIGHTFACE TEST")
        print("-------------------------")
        print(f"Model: {MODEL_NAME}")
        print(f"Provider: {PROVIDER}")
        print("Model Status: READY")
        print(f"ONNX files: {len(model_files)}")
        print(f"Image: {args.image}")
        print(f"Detected faces: {len(faces)}")

        annotated = image.copy()
        for index, face in enumerate(faces, start=1):
            box = [int(value) for value in face.bbox]
            embedding = valid_embedding(face)
            score = float(face.det_score)
            print(f"\nFace {index}:")
            print(f"- Bounding Box: {box}")
            print(f"- Detection Score: {score:.6f}")
            print(f"- Embedding Dimension: {embedding.size}")
            print("- Embedding Valid: True")
            cv2.rectangle(annotated, (box[0], box[1]), (box[2], box[3]), (0, 255, 0), 2)
            cv2.putText(
                annotated,
                f"Face {index}: {score:.3f}",
                (box[0], max(20, box[1] - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 255, 0),
                2,
            )

        output_dir = EXPERIMENT_DIR / "outputs"
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / f"{args.image.stem}_result.jpg"
        encoded_ok, encoded_result = cv2.imencode(".jpg", annotated)
        if not encoded_ok:
            raise RuntimeError("Không thể mã hóa ảnh kết quả.")
        encoded_result.tofile(output_path)
        print(f"\nOutput: {output_path}")
        return 0 if faces else 2
    except (FileNotFoundError, ValueError, RuntimeError, OSError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
