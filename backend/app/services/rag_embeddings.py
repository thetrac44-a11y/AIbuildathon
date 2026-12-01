from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx
import numpy as np

from app.core.config import settings
from app.db.connection import is_postgres_connection
from app.services.ai_entities import strip_vn_accents

LOCAL_EMBEDDING_MODEL_NAME = "local_ngram_v1_256d"
LOCAL_EMBEDDING_DIM = 256
DEFAULT_GEMINI_EMBEDDING_MODEL = "gemini-embedding-001"
HR_POLICY_EMBEDDING_DIM = 768
TRANSIENT_EMBED_HTTP_STATUSES = {429, 500, 502, 503, 504}

VN_STOPWORDS = {
    "la", "cua", "va", "cac", "nhung", "co", "duoc", "cho", "toi", "minh", "ban",
    "theo", "ve", "trong", "khi", "nao", "nhu", "the", "khong", "can", "bao",
    "nhieu", "may", "gi", "ra", "sao", "mot", "voi", "tu", "den", "thi", "se",
    "da", "dang", "de", "tai", "hay", "hoac", "neu", "ma", "nay", "do", "bi",
    "ve", "bang", "qua", "len", "xuong", "o", "tren", "duoi", "cung", "het",
}

# Accented stopword forms so meaningful nouns like "thẻ" (card) or "từ" (in "thẻ từ") aren't erased by "thế"/"từ" collisions
VN_STOPWORDS_ACCENTED = {
    "là", "của", "và", "các", "những", "có", "được", "cho", "tôi", "mình", "bạn",
    "theo", "về", "trong", "khi", "nào", "như", "thế", "không", "cần", "bao",
    "nhiêu", "mấy", "gì", "ra", "sao", "một", "với", "đến", "thì", "sẽ",
    "đã", "đang", "để", "tại", "hay", "hoặc", "nếu", "mà", "này", "đó", "bị",
    "bằng", "quá", "lên", "xuống", "ở", "trên", "dưới", "cũng", "hết",
}

# Domain concept normalization (boosts Vietnamese semantic recall offline without distorting exact text)
HR_CONCEPT_ALIASES: List[Tuple[str, str]] = [
    (r"\b(?:di muon|tre gio|vao muon|cham gio)\b", "__concept_di_muon__"),
    (r"\b(?:an han|grace|qua bao nhieu phut|sau 08:35|5 phut)\b", "__concept_an_han_muon__"),
    (r"\b(?:thieu cham cong|quen cham cong|thieu gio vao|thieu gio ra|missing_punch)\b", "__concept_thieu_cham_cong__"),
    (r"\b(?:nghi phep|don nghi|don phep|xin nghi|phep nam|quy phep)\b", "__concept_nghi_phep__"),
    (r"\b(?:huy don|tu huy|huy phep)\b", "__concept_huy_don_phep__"),
    (r"\b(?:tang ca|lam them gio|overtime|\bot\b|cuoi tuan)\b", "__concept_tang_ca_ot__"),
    (r"\b(?:doi mat khau|thay doi mat khau|quen mat khau|bao mat tai khoan)\b", "__concept_doi_mat_khau__"),
    (r"\b(?:gio lam viec|nghi trua|08:30|17:30|ca lam viec|gio cong chuan)\b", "__concept_gio_lam_viec__"),
    (r"\b(?:phe duyet cap cao|ban dieu hanh|requires_executive_approval)\b", "__concept_phe_duyet_cap_cao__"),
    (r"\b(?:nghi trung|cung nghi|tap trung cap phong|25%|leave_cluster)\b", "__concept_r5_nghi_trung__"),
    (r"\b(?:vuot quy phep|leave_over_balance)\b", "__concept_r8_vuot_quy__"),
    (r"\b(?:giong het|trung giay|identical_punch)\b", "__concept_r6_trung_giay__"),
    (r"\b(?:ngay le|nghi le|tet duong|quoc khanh|30/04|01/05|02/09)\b", "__concept_ngay_le__"),
]


class EmbeddingProviderError(RuntimeError):
    """Raised when an external embedding provider fails or is misconfigured."""


class EmbeddingDimensionMismatchError(EmbeddingProviderError):
    """Raised when an embedding model returns a vector dimension incompatible with the target schema (e.g., != 768)."""


def _sanitize_secret(text: str, secret: str) -> str:
    """Guarantee API keys never appear in error strings, logs, or responses."""
    msg = str(text or "")
    if secret:
        msg = msg.replace(secret, "[REDACTED]")
    msg = re.sub(r"(?:key|api_key|x-goog-api-key)\s*[=:]\s*[A-Za-z0-9_\-]{12,}", "key=[REDACTED]", msg, flags=re.IGNORECASE)
    return msg


def resolve_gemini_embedding_model(explicit_model: Optional[str] = None) -> str:
    """Resolve the single authoritative Gemini embedding model from explicit arg or GEMINI_EMBEDDING_MODEL."""
    candidate = (
        explicit_model
        or os.getenv("GEMINI_EMBEDDING_MODEL")
        or settings.gemini_embedding_model
        or DEFAULT_GEMINI_EMBEDDING_MODEL
    ).strip()
    if candidate.startswith("models/"):
        candidate = candidate[len("models/") :]
    return candidate or DEFAULT_GEMINI_EMBEDDING_MODEL


def resolve_gemini_api_key() -> str:
    """Read Gemini API key strictly from server environment variables (never DB, never frontend)."""
    return (os.getenv("GEMINI_API_KEY") or os.getenv("LLM_API_KEY") or "").strip()


@dataclass
class EmbeddingResolution:
    provider: "EmbeddingProvider"
    requested_provider: str
    offline_fallback: bool = False
    fallback_reason: Optional[str] = None


def tokenize_vietnamese_for_rag(text: str) -> List[str]:
    """Dual-channel Vietnamese tokenizer (accented + accent-folded + rule codes + domain concepts)."""
    lower = (text or "").lower()
    ascii_text = strip_vn_accents(lower)

    raw_accented = re.findall(r"[a-z0-9\u00c0-\u1ef9_:%/]+", lower)
    raw_ascii = re.findall(r"[a-z0-9_:%/]+", ascii_text)

    tokens: List[str] = []
    # Accent-folded unigrams (filtered by stopwords)
    clean_ascii = [t for t in raw_ascii if len(t) >= 2 and t not in VN_STOPWORDS]
    tokens.extend(clean_ascii)

    # Preserve accented forms when they differ (distinguishes Vietnamese words like "thức" vs "thực", "thẻ" vs "thế")
    clean_accented = [t for t in raw_accented if len(t) >= 2 and t not in VN_STOPWORDS_ACCENTED]
    for t in clean_accented:
        if t != strip_vn_accents(t):
            tokens.append(f"vn:{t}")

    # Accented bigrams (exact Vietnamese compound words: "công_thức" != "công_thực")
    for i in range(len(clean_accented) - 1):
        tokens.append(f"vbg:{clean_accented[i]}_{clean_accented[i + 1]}")

    # Accent-folded word bigrams (fallback for unaccented user typing)
    for i in range(len(clean_ascii) - 1):
        tokens.append(f"bg:{clean_ascii[i]}_{clean_ascii[i + 1]}")

    # Boost exact rule codes R1-R8
    for rc in re.findall(r"\br[1-8]\b", ascii_text):
        tokens.append(f"rule:{rc}")
        tokens.append(f"rule:{rc}")

    # Domain concept tags
    for pat, tag in HR_CONCEPT_ALIASES:
        if re.search(pat, ascii_text):
            tokens.append(tag)

    return tokens


def _stable_hash_bucket(feature: str, dim: int) -> Tuple[int, float]:
    """Process-deterministic signed feature hashing using blake2b (independent of PYTHONHASHSEED)."""
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    val = int.from_bytes(digest, "little", signed=False)
    bucket = val % dim
    sign = 1.0 if ((val >> 63) & 1) == 0 else -1.0
    return bucket, sign


class EmbeddingProvider(ABC):
    model_name: str
    dimension: int
    is_offline: bool

    @abstractmethod
    def embed_texts(self, texts: Sequence[str]) -> List[List[float]]:
        """Embed a batch of document chunk strings into dense float vectors."""

    def embed_query(self, text: str) -> List[float]:
        vecs = self.embed_texts([text])
        return vecs[0] if vecs else [0.0] * self.dimension


class LocalFeatureHashEmbeddingProvider(EmbeddingProvider):
    """Deterministic offline dense embedding engine (signed feature hashing over VN unigrams/bigrams/char n-grams + L2 norm).

    Produces real unit-normalized 256-d float vectors compatible with both SQLite cosine search and Supabase pgvector.
    Honestly reports model_name='local_ngram_v1_256d' (never pretends to be an external cloud model).
    """

    def __init__(self, dimension: int = LOCAL_EMBEDDING_DIM) -> None:
        self.dimension = dimension
        self.model_name = LOCAL_EMBEDDING_MODEL_NAME
        self.is_offline = True

    def _embed_single(self, text: str) -> List[float]:
        vec = np.zeros(self.dimension, dtype=np.float64)
        tokens = tokenize_vietnamese_for_rag(text)
        if not tokens:
            return [0.0] * self.dimension

        counts = Counter(tokens)
        for tok, tf in counts.items():
            sublinear_tf = 1.0 + math.log(tf)
            if tok.startswith("rule:") or tok.startswith("__concept_"):
                weight = 2.0 * sublinear_tf
            elif tok.startswith("bg:"):
                weight = 1.4 * sublinear_tf
            elif tok.startswith("vn:"):
                weight = 1.2 * sublinear_tf
            else:
                weight = 1.3 * sublinear_tf
            idx, sign = _stable_hash_bucket(tok, self.dimension)
            vec[idx] += sign * weight

        # Character 3- and 4-grams for Vietnamese morphological & typo resilience
        ascii_words = [
            w for w in re.findall(r"[a-z0-9]{3,}", strip_vn_accents((text or "").lower()))
            if w not in VN_STOPWORDS
        ]
        char_counts: Counter[str] = Counter()
        for w in ascii_words:
            padded = f"<{w}>"
            for n in (3, 4):
                for i in range(len(padded) - n + 1):
                    char_counts[f"cg{n}:{padded[i : i + n]}"] += 1
        for cg, tf in char_counts.items():
            idx, sign = _stable_hash_bucket(cg, self.dimension)
            vec[idx] += sign * 0.45 * (1.0 + math.log(tf))

        norm = float(np.linalg.norm(vec))
        if norm > 1e-12:
            vec = vec / norm
        return [round(float(x), 6) for x in vec.tolist()]

    def embed_texts(self, texts: Sequence[str]) -> List[List[float]]:
        return [self._embed_single(t) for t in texts]


class GeminiEmbeddingProvider(EmbeddingProvider):
    """Real Google Gemini Embedding API provider via httpx.

    Security & Compatibility Guarantees:
    - Uses a single unified model (`GEMINI_EMBEDDING_MODEL`, default `gemini-embedding-001`)
      and fixed `outputDimensionality=768` for BOTH documents (`RETRIEVAL_DOCUMENT`) and queries (`RETRIEVAL_QUERY`).
    - Sends API key strictly via HTTP header `x-goog-api-key` (never in URL query string or logs).
    - Strictly enforces expected vector dimensionality (`768`): raises `EmbeddingDimensionMismatchError`
      rather than silently changing dimension.
    - Applies L2 normalization for consistent cosine similarity on truncated Matryoshka vectors.
    """

    def __init__(
        self,
        api_key: str,
        model_name: Optional[str] = None,
        output_dimensionality: int = HR_POLICY_EMBEDDING_DIM,
        timeout_seconds: float = 15.0,
        max_retries: int = 2,
    ) -> None:
        if not api_key or not api_key.strip():
            raise EmbeddingProviderError("Thiếu GEMINI_API_KEY / LLM_API_KEY để gọi Gemini Embedding API.")
        if int(output_dimensionality) <= 0:
            raise EmbeddingProviderError("output_dimensionality phải là số nguyên dương.")
        self._api_key = api_key.strip()
        self.model_name = resolve_gemini_embedding_model(model_name)
        self.output_dimensionality = int(output_dimensionality)
        self.dimension = int(output_dimensionality)
        self.is_offline = False
        self._timeout = float(timeout_seconds)
        self._max_retries = max(0, min(int(max_retries), 4))

    def _call_embed(self, text: str, task_type: str) -> List[float]:
        model_path = self.model_name if self.model_name.startswith("models/") else f"models/{self.model_name}"
        url = f"https://generativelanguage.googleapis.com/v1beta/{model_path}:embedContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }
        payload = {
            "model": model_path,
            "content": {"parts": [{"text": (text or "")[:8000]}]},
            "taskType": task_type,
            "outputDimensionality": self.output_dimensionality,
        }

        total_attempts = self._max_retries + 1
        last_error: Optional[Exception] = None

        for attempt in range(1, total_attempts + 1):
            try:
                with httpx.Client(timeout=self._timeout) as client:
                    resp = client.post(url, headers=headers, json=payload)

                if resp.status_code == 200:
                    data = resp.json()
                    values = data.get("embedding", {}).get("values")
                    if not isinstance(values, list) or not values:
                        raise EmbeddingProviderError("Gemini Embedding API trả về vector rỗng.")

                    arr = np.asarray(values, dtype=np.float64)
                    if arr.ndim != 1 or not np.all(np.isfinite(arr)):
                        raise EmbeddingProviderError("Gemini Embedding API trả về giá trị vector không hợp lệ (NaN/Inf).")

                    actual_dim = int(arr.shape[0])
                    if actual_dim != self.output_dimensionality:
                        raise EmbeddingDimensionMismatchError(
                            f"Model embedding '{self.model_name}' trả về {actual_dim} chiều, không tương thích với "
                            f"yêu cầu {self.output_dimensionality} chiều (vector({self.output_dimensionality})). "
                            "Hệ thống không tự ý thay đổi dimension; vui lòng dùng model hỗ trợ "
                            f"outputDimensionality={self.output_dimensionality} (như gemini-embedding-001) "
                            "hoặc đề xuất migration bảng an toàn."
                        )

                    norm = float(np.linalg.norm(arr))
                    if norm <= 1e-12:
                        raise EmbeddingProviderError("Gemini Embedding API trả về vector chuẩn 0 không hợp lệ.")
                    arr = arr / norm
                    return [round(float(x), 6) for x in arr.tolist()]

                body_preview = _sanitize_secret(resp.text[:220], self._api_key)
                if resp.status_code == 400 and "outputdimensionality" in body_preview.lower():
                    raise EmbeddingDimensionMismatchError(
                        f"Model embedding '{self.model_name}' không hỗ trợ outputDimensionality={self.output_dimensionality} "
                        f"(HTTP 400: {body_preview}). Không tự động đổi dimension; cần đổi model tương thích hoặc migration an toàn."
                    )

                err = EmbeddingProviderError(f"Gemini Embedding API lỗi HTTP {resp.status_code}: {body_preview}")
                last_error = err
                if resp.status_code not in TRANSIENT_EMBED_HTTP_STATUSES or attempt == total_attempts:
                    raise err

            except EmbeddingDimensionMismatchError:
                raise
            except EmbeddingProviderError:
                if attempt == total_attempts:
                    raise
            except Exception as exc:
                safe_msg = _sanitize_secret(str(exc), self._api_key)
                last_error = EmbeddingProviderError(f"Không thể kết nối Gemini Embedding API: {safe_msg}")
                if attempt == total_attempts:
                    raise last_error from exc

            time.sleep(min(0.5 * (2 ** (attempt - 1)), 2.0))

        raise last_error or EmbeddingProviderError("Gemini Embedding API thất bại không xác định.")

    def embed_texts(self, texts: Sequence[str]) -> List[List[float]]:
        return [self._call_embed(t, "RETRIEVAL_DOCUMENT") for t in texts]

    def embed_query(self, text: str) -> List[float]:
        return self._call_embed(text, "RETRIEVAL_QUERY")


def get_hr_policy_gemini_embedding_provider(
    *,
    api_key: Optional[str] = None,
    model_name: Optional[str] = None,
    output_dimensionality: int = HR_POLICY_EMBEDDING_DIM,
) -> Optional[GeminiEmbeddingProvider]:
    """Build the unified Gemini 768-d embedding provider for HR policy documents & queries (None if key unset)."""
    resolved_key = (api_key if api_key is not None else resolve_gemini_api_key()).strip()
    if not resolved_key:
        return None
    return GeminiEmbeddingProvider(
        api_key=resolved_key,
        model_name=resolve_gemini_embedding_model(model_name),
        output_dimensionality=output_dimensionality,
    )


def read_embedding_settings(conn: Any) -> Dict[str, Any]:
    """Read embedding.provider, embedding.model_name, and embedding.chunk_size from system_settings safely."""
    out: Dict[str, Any] = {
        "provider": "local_bm25_hybrid",
        "model_name": LOCAL_EMBEDDING_MODEL_NAME,
        "chunk_size": 600,
    }
    try:
        rows = conn.execute(
            "SELECT setting_key, setting_value FROM system_settings WHERE setting_key IN ('embedding.provider', 'embedding.model_name', 'embedding.chunk_size')"
        ).fetchall()
        for r in rows:
            k = r["setting_key"]
            v = str(r["setting_value"]).strip()
            if k == "embedding.provider" and v:
                out["provider"] = v.lower()
            elif k == "embedding.model_name" and v:
                out["model_name"] = v
            elif k == "embedding.chunk_size" and v.isdigit():
                out["chunk_size"] = max(180, min(int(v), 2000))
    except Exception:
        if is_postgres_connection(conn):
            try:
                conn.rollback()
            except Exception:
                pass
    return out


def resolve_embedding_provider(
    conn: Any,
    allow_offline_fallback: bool = True,
    override_provider: Optional[str] = None,
) -> EmbeddingResolution:
    """Resolve active embedding provider honestly (never fakes cloud embedding when API key is missing)."""
    cfg = read_embedding_settings(conn)
    requested = (override_provider or cfg["provider"] or "local_bm25_hybrid").strip().lower()

    if requested == "gemini":
        api_key = resolve_gemini_api_key()
        if api_key:
            model = cfg["model_name"]
            if not model or "text-embedding-3" in model or model.startswith("local_") or model == "text-embedding-004":
                model = resolve_gemini_embedding_model()
            return EmbeddingResolution(
                provider=GeminiEmbeddingProvider(
                    api_key=api_key,
                    model_name=model,
                    output_dimensionality=HR_POLICY_EMBEDDING_DIM,
                ),
                requested_provider="gemini",
                offline_fallback=False,
            )
        if not allow_offline_fallback:
            raise EmbeddingProviderError("embedding.provider=gemini nhưng chưa cấu hình LLM_API_KEY.")
        return EmbeddingResolution(
            provider=LocalFeatureHashEmbeddingProvider(),
            requested_provider="gemini",
            offline_fallback=True,
            fallback_reason="Chưa cấu hình LLM_API_KEY; chuyển sang Local Offline Embedding (local_ngram_v1_256d).",
        )

    return EmbeddingResolution(
        provider=LocalFeatureHashEmbeddingProvider(),
        requested_provider=requested,
        offline_fallback=False,
    )


def vector_to_pg_literal(vec: Sequence[float]) -> str:
    return "[" + ",".join(f"{float(x):.6f}" for x in vec) + "]"


def vector_to_json(vec: Sequence[float]) -> str:
    return json.dumps([round(float(x), 6) for x in vec], separators=(",", ":"))


def json_to_vector(raw: Any) -> Optional[np.ndarray]:
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)):
        return np.asarray(raw, dtype=np.float64)
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list) and parsed:
                return np.asarray(parsed, dtype=np.float64)
        except Exception:
            return None
    return None


def cosine_similarity(vec_a: Sequence[float] | np.ndarray, vec_b: Sequence[float] | np.ndarray) -> float:
    a = np.asarray(vec_a, dtype=np.float64)
    b = np.asarray(vec_b, dtype=np.float64)
    if a.shape != b.shape or a.size == 0:
        return 0.0
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return float(np.dot(a, b) / (na * nb))
