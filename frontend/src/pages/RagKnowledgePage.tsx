import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  Eye,
  FileCode2,
  FileText,
  Layers,
  Power,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Trash2,
  Upload,
  UploadCloud,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { ApiError, apiFetch } from '../lib/api';
import { ConfirmModal } from '../components/ui/ConfirmModal';
import { ColumnDef, DataTable } from '../components/ui/DataTable';
import { ErrorState } from '../components/ui/ErrorState';
import { FilterBar } from '../components/ui/FilterBar';
import { KpiCard } from '../components/ui/KpiCard';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { BadgeVariant, StatusBadge } from '../components/ui/StatusBadge';

const ALLOWED_EXTENSIONS = ['.pdf', '.docx', '.txt', '.md'];
const MAX_UPLOAD_BYTES = 10 * 1024 * 1024; // 10 MB

export interface RagDocRow {
  document_id: number;
  title: string;
  original_file_name: string;
  file_type: string;
  document_type: string;
  version_label: string | null;
  status: 'processing' | 'active' | 'archived' | 'failed' | string;
  is_current: boolean;
  is_active: boolean;
  visibility: string;
  effective_from: string | null;
  effective_to: string | null;
  supersedes_document_id: number | null;
  uploaded_by_username: string | null;
  uploaded_by_name: string | null;
  uploaded_at: string | null;
  processed_at: string | null;
  chunk_count: number;
  byte_size: number;
  page_count: number;
  indexing_state: string;
  processing_error: string | null;
  embedding_model: string | null;
  embedding_dim: number | null;
  injection_flagged_chunks: number;
  quarantined_chunks: number;
}

interface RagChunkItem {
  chunk_id: number;
  document_id: number;
  chunk_index: number;
  content: string;
  embedding_model: string | null;
  embedding_dim: number | null;
  has_embedding: boolean;
  metadata: Record<string, unknown>;
  created_at: string;
}

interface RagDocDetail extends RagDocRow {
  checksum_sha256: string | null;
  char_count: number;
  source_content: string;
  metadata: Record<string, unknown>;
  chunks: RagChunkItem[];
}

interface RagListResponse {
  total: number;
  summary?: {
    active: number;
    archived: number;
    processing: number;
    failed: number;
    total_chunks: number;
  };
  items: RagDocRow[];
}

const DOC_TYPE_LABELS: Record<string, string> = {
  policy: 'Nội quy lao động',
  attendance_policy: 'Quy chế chấm công',
  anomaly_guide: 'Quy tắc R1–R8',
  hr_handbook: 'Sổ tay nhân sự',
  other: 'Tài liệu khác',
};

const VISIBILITY_LABELS: Record<string, string> = {
  all: 'Toàn công ty',
  manager_up: 'Từ Trưởng phòng trở lên',
  hr_exec_only: 'HR & Ban lãnh đạo',
  hr_only: 'Chỉ bộ phận Nhân sự (HR)',
};

function formatFileSize(bytes: number): string {
  if (!bytes || bytes <= 0) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatDateTimeShort(raw: string | null): string {
  if (!raw) return '—';
  return String(raw).replace('T', ' ').slice(0, 16);
}

function bumpVersionLabel(current: string | null): string {
  if (!current) return 'v1.1';
  const match = /^v?(\d+)\.(\d+)$/i.exec(current.trim());
  if (match) {
    return `v${match[1]}.${Number(match[2]) + 1}`;
  }
  return `${current.trim()}-new`;
}

function getFileExtension(name: string): string {
  const idx = name.lastIndexOf('.');
  return idx >= 0 ? name.slice(idx).toLowerCase() : '';
}

function renderProcessingBadge(doc: RagDocRow) {
  if (doc.status === 'processing' || doc.indexing_state === 'processing') {
    return <StatusBadge label="Đang xử lý" variant="pending" />;
  }
  if (doc.status === 'failed' || doc.indexing_state === 'failed') {
    return <StatusBadge label="Lỗi xử lý" variant="high" />;
  }
  if (doc.chunk_count > 0 && (doc.indexing_state === 'indexed' || doc.status === 'active' || doc.status === 'archived')) {
    return <StatusBadge label="Đã đánh chỉ mục" variant="approved" />;
  }
  return <StatusBadge label={doc.indexing_state || doc.status} variant="info" />;
}

function renderFileTypeBadge(fileType: string) {
  const upper = (fileType || 'OTHER').toUpperCase();
  const variantMap: Record<string, BadgeVariant> = {
    PDF: 'high',
    DOCX: 'info',
    MD: 'approved',
    TXT: 'dismissed',
  };
  return <StatusBadge label={upper} variant={variantMap[upper] || 'info'} />;
}

export const RagKnowledgePage: React.FC = () => {
  const { showToast } = useAuth();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // List & filters
  const [docs, setDocs] = useState<RagDocRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [fileTypeFilter, setFileTypeFilter] = useState('all');
  const [docTypeFilter, setDocTypeFilter] = useState('all');

  // Upload panel / form state
  const [uploadTab, setUploadTab] = useState<'file' | 'text'>('file');
  const [dragActive, setDragActive] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [fileValidationError, setFileValidationError] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [documentType, setDocumentType] = useState('policy');
  const [versionLabel, setVersionLabel] = useState('v1.0');
  const [visibility, setVisibility] = useState('all');
  const [effectiveFrom, setEffectiveFrom] = useState('');
  const [effectiveTo, setEffectiveTo] = useState('');
  const [supersedesDoc, setSupersedesDoc] = useState<RagDocRow | null>(null);
  const [textFileName, setTextFileName] = useState('quy_dinh_moi.md');
  const [textContent, setTextContent] = useState('');
  const [uploading, setUploading] = useState(false);

  // Per-row action loading states
  const [busyDocId, setBusyDocId] = useState<number | null>(null);

  // Detail modal state
  const [detailDocId, setDetailDocId] = useState<number | null>(null);
  const [detailData, setDetailData] = useState<RagDocDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [detailTab, setDetailTab] = useState<'chunks' | 'content'>('chunks');

  // Delete confirmation modal state
  const [deleteTarget, setDeleteTarget] = useState<RagDocRow | null>(null);
  const [deleting, setDeleting] = useState(false);

  const loadDocs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<RagListResponse>('/rag/documents');
      setDocs(Array.isArray(res.items) ? res.items : []);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không thể tải danh sách tài liệu RAG.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDocs();
  }, [loadDocs]);

  const loadDetail = useCallback(async (docId: number) => {
    setDetailDocId(docId);
    setDetailLoading(true);
    setDetailError(null);
    setDetailData(null);
    setDetailTab('chunks');
    try {
      const detail = await apiFetch<RagDocDetail>(`/rag/documents/${docId}`);
      setDetailData(detail);
    } catch (err) {
      setDetailError(err instanceof ApiError ? err.message : 'Không thể tải chi tiết tài liệu RAG.');
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const summaryStats = useMemo(() => {
    const active = docs.filter((d) => d.is_active).length;
    const archived = docs.filter((d) => d.status === 'archived').length;
    const failed = docs.filter((d) => d.status === 'failed').length;
    const totalChunks = docs.reduce((acc, d) => acc + (Number(d.chunk_count) || 0), 0);
    return { total: docs.length, active, archived, failed, totalChunks };
  }, [docs]);

  const filteredDocs = useMemo(() => {
    const q = search.trim().toLowerCase();
    return docs.filter((doc) => {
      if (statusFilter !== 'all') {
        if (statusFilter === 'active' && !doc.is_active) return false;
        if (statusFilter === 'archived' && doc.status !== 'archived') return false;
        if (statusFilter === 'processing' && doc.status !== 'processing') return false;
        if (statusFilter === 'failed' && doc.status !== 'failed') return false;
      }
      if (fileTypeFilter !== 'all' && (doc.file_type || '').toUpperCase() !== fileTypeFilter) {
        return false;
      }
      if (docTypeFilter !== 'all' && doc.document_type !== docTypeFilter) {
        return false;
      }
      if (q) {
        const hay = `${doc.title} ${doc.original_file_name} ${doc.version_label || ''} ${doc.uploaded_by_name || ''} ${doc.uploaded_by_username || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [docs, search, statusFilter, fileTypeFilter, docTypeFilter]);

  const resetUploadForm = () => {
    setSelectedFile(null);
    setFileValidationError(null);
    setTitle('');
    setDocumentType('policy');
    setVersionLabel('v1.0');
    setVisibility('all');
    setEffectiveFrom('');
    setEffectiveTo('');
    setSupersedesDoc(null);
    setTextFileName('quy_dinh_moi.md');
    setTextContent('');
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handlePickedFile = (file: File | null) => {
    setFileValidationError(null);
    if (!file) {
      setSelectedFile(null);
      return;
    }
    const ext = getFileExtension(file.name);
    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      setSelectedFile(null);
      setFileValidationError(
        `Định dạng "${ext || 'không xác định'}" không được hỗ trợ. Chỉ chấp nhận: PDF, DOCX, TXT, MD.`
      );
      return;
    }
    if (file.size === 0) {
      setSelectedFile(null);
      setFileValidationError('Tệp tải lên rỗng (0 bytes). Vui lòng chọn tệp hợp lệ.');
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      setSelectedFile(null);
      setFileValidationError(
        `Kích thước tệp (${formatFileSize(file.size)}) vượt quá giới hạn tối đa 10 MB.`
      );
      return;
    }
    setSelectedFile(file);
    if (!title.trim()) {
      const stem = file.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ').trim();
      setTitle(stem);
    }
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    const dropped = e.dataTransfer?.files?.[0] || null;
    if (dropped) {
      setUploadTab('file');
      handlePickedFile(dropped);
    }
  };

  const handleUploadSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFileValidationError(null);

    if (uploadTab === 'file') {
      if (!selectedFile) {
        setFileValidationError('Vui lòng chọn hoặc kéo thả một tệp PDF, DOCX, TXT hoặc MD.');
        return;
      }
      const cleanTitle = title.trim();
      if (cleanTitle.length < 2) {
        setFileValidationError('Tiêu đề tài liệu phải có tối thiểu 2 ký tự.');
        return;
      }

      const fd = new FormData();
      fd.append('file', selectedFile);
      fd.append('title', cleanTitle);
      fd.append('document_type', documentType);
      fd.append('version_label', versionLabel.trim() || 'v1.0');
      fd.append('visibility', visibility);
      if (effectiveFrom.trim()) fd.append('effective_from', effectiveFrom.trim());
      if (effectiveTo.trim()) fd.append('effective_to', effectiveTo.trim());
      if (supersedesDoc) fd.append('supersedes_document_id', String(supersedesDoc.document_id));

      setUploading(true);
      try {
        const res = await apiFetch<{ document_id: number; chunk_count: number; title: string }>(
          '/rag/documents/upload',
          { method: 'POST', body: fd }
        );
        showToast(
          `Đã tải lên và đánh chỉ mục "${res.title || cleanTitle}" (${res.chunk_count} chunks).`,
          'success'
        );
        resetUploadForm();
        await loadDocs();
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Tải lên tài liệu thất bại.';
        setFileValidationError(msg);
        showToast(msg, 'error');
      } finally {
        setUploading(false);
      }
      return;
    }

    // Direct Markdown/text paste submission
    if (title.trim().length < 2 || textContent.trim().length < 10) {
      setFileValidationError('Vui lòng nhập tiêu đề (≥ 2 ký tự) và nội dung tài liệu (≥ 10 ký tự).');
      return;
    }
    setUploading(true);
    try {
      const res = await apiFetch<{ document_id: number; chunk_count: number }>('/rag/documents', {
        method: 'POST',
        body: JSON.stringify({
          title: title.trim(),
          original_file_name: textFileName.trim() || 'quy_dinh_moi.md',
          document_type: documentType,
          version_label: versionLabel.trim() || 'v1.0',
          visibility,
          effective_from: effectiveFrom.trim() || null,
          effective_to: effectiveTo.trim() || null,
          supersedes_document_id: supersedesDoc ? supersedesDoc.document_id : null,
          content: textContent,
        }),
      });
      showToast(`Đã lưu và đánh chỉ mục ${res.chunk_count} đoạn tri thức RAG.`, 'success');
      resetUploadForm();
      await loadDocs();
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Lưu tài liệu thất bại.';
      setFileValidationError(msg);
      showToast(msg, 'error');
    } finally {
      setUploading(false);
    }
  };

  const handleToggleActive = async (doc: RagDocRow) => {
    const nextActive = !doc.is_active;
    setBusyDocId(doc.document_id);
    try {
      await apiFetch(`/rag/documents/${doc.document_id}/status`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: nextActive }),
      });
      showToast(
        nextActive
          ? `Đã kích hoạt tài liệu "${doc.title}" cho Trợ lý AI.`
          : `Đã vô hiệu hóa tài liệu "${doc.title}" (tạm ngưng tra cứu AI).`,
        'success'
      );
      await loadDocs();
      if (detailDocId === doc.document_id) {
        await loadDetail(doc.document_id);
      }
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể cập nhật trạng thái tài liệu.', 'error');
    } finally {
      setBusyDocId(null);
    }
  };

  const handleReindex = async (doc: RagDocRow) => {
    setBusyDocId(doc.document_id);
    try {
      const res = await apiFetch<{ chunk_count: number; embedding_model?: string }>(
        `/rag/documents/${doc.document_id}/reindex`,
        { method: 'POST' }
      );
      showToast(
        `Đã re-index "${doc.title}" thành công (${res.chunk_count} chunks).`,
        'success'
      );
      await loadDocs();
      if (detailDocId === doc.document_id) {
        await loadDetail(doc.document_id);
      }
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Re-index tài liệu thất bại.', 'error');
    } finally {
      setBusyDocId(null);
    }
  };

  const handleStartReupload = (doc: RagDocRow) => {
    setSupersedesDoc(doc);
    setTitle(doc.title);
    setDocumentType(doc.document_type || 'policy');
    setVersionLabel(bumpVersionLabel(doc.version_label));
    setVisibility(doc.visibility || 'all');
    setUploadTab('file');
    setSelectedFile(null);
    setFileValidationError(null);
    setDetailDocId(null);
    window.scrollTo?.({ top: 0, behavior: 'smooth' });
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      const res = await apiFetch<{ deleted_document_id: number; deleted_chunks?: number }>(
        `/rag/documents/${deleteTarget.document_id}`,
        { method: 'DELETE' }
      );
      showToast(
        `Đã xóa tài liệu "${deleteTarget.title}" cùng ${res.deleted_chunks ?? deleteTarget.chunk_count} chunks.`,
        'info'
      );
      if (detailDocId === deleteTarget.document_id) {
        setDetailDocId(null);
      }
      setDeleteTarget(null);
      await loadDocs();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Xóa tài liệu thất bại.', 'error');
    } finally {
      setDeleting(false);
    }
  };

  const columns: ColumnDef<RagDocRow>[] = [
    {
      key: 'title',
      header: 'Tên tài liệu',
      render: (r) => (
        <div className="min-w-[180px] max-w-[280px]">
          <button
            type="button"
            onClick={() => void loadDetail(r.document_id)}
            className="text-left font-semibold text-slate-900 hover:text-brand-blue transition-colors break-words"
          >
            {r.title}
          </button>
          <div className="mt-0.5 flex items-center gap-1.5 flex-wrap text-[11px] text-slate-500">
            <span className="font-mono truncate max-w-[180px]" title={r.original_file_name}>
              {r.original_file_name}
            </span>
            <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 font-medium text-[10px]">
              {r.version_label || 'v1.0'}
            </span>
          </div>
          {r.processing_error && (
            <p className="mt-1 text-[10px] text-brand-red line-clamp-1" title={r.processing_error}>
              Lỗi: {r.processing_error}
            </p>
          )}
        </div>
      ),
    },
    {
      key: 'file_type',
      header: 'Loại file',
      render: (r) => (
        <div className="space-y-1">
          {renderFileTypeBadge(r.file_type)}
          <p className="text-[10px] text-slate-500 whitespace-nowrap">
            {DOC_TYPE_LABELS[r.document_type] || r.document_type}
          </p>
        </div>
      ),
    },
    {
      key: 'uploaded_at',
      header: 'Ngày tải lên',
      render: (r) => (
        <div className="text-xs text-slate-700 whitespace-nowrap">
          <p>{formatDateTimeShort(r.uploaded_at)}</p>
          {r.processed_at && (
            <p className="text-[10px] text-slate-400">Index: {formatDateTimeShort(r.processed_at)}</p>
          )}
        </div>
      ),
    },
    {
      key: 'uploaded_by',
      header: 'Người tải lên',
      render: (r) => (
        <div className="text-xs text-slate-700 whitespace-nowrap">
          <p className="font-medium">{r.uploaded_by_name || r.uploaded_by_username || 'Hệ thống'}</p>
          {r.uploaded_by_name && r.uploaded_by_username && (
            <p className="text-[10px] text-slate-400">{r.uploaded_by_username}</p>
          )}
        </div>
      ),
    },
    {
      key: 'chunk_count',
      header: 'Số chunks',
      render: (r) => (
        <div className="whitespace-nowrap">
          <span className="font-semibold text-slate-900">{r.chunk_count}</span>
          <span className="text-[11px] text-slate-500"> đoạn</span>
          {r.embedding_dim && (
            <p className="text-[10px] text-slate-400">{r.embedding_dim}d vector</p>
          )}
        </div>
      ),
    },
    {
      key: 'processing_status',
      header: 'Trạng thái xử lý',
      render: (r) => renderProcessingBadge(r),
    },
    {
      key: 'is_active',
      header: 'Trạng thái hoạt động',
      render: (r) =>
        r.is_active ? (
          <StatusBadge label="Đang hoạt động" variant="approved" />
        ) : (
          <StatusBadge label="Đã vô hiệu hóa" variant="dismissed" />
        ),
    },
    {
      key: 'actions',
      header: 'Thao tác',
      render: (r) => {
        const isBusy = busyDocId === r.document_id;
        return (
          <div className="flex items-center gap-1.5 flex-wrap min-w-[230px]">
            <button
              type="button"
              onClick={() => void loadDetail(r.document_id)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-brand-border bg-white text-slate-700 text-[11px] font-medium hover:bg-slate-50"
              title="Xem chi tiết & danh sách chunks"
            >
              <Eye className="w-3 h-3" /> Chi tiết
            </button>
            <button
              type="button"
              disabled={isBusy || (!r.is_active && (r.status === 'failed' || r.chunk_count === 0))}
              onClick={() => void handleToggleActive(r)}
              className={`inline-flex items-center gap-1 px-2 py-1 rounded-md border text-[11px] font-medium disabled:opacity-40 ${
                r.is_active
                  ? 'border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100'
                  : 'border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100'
              }`}
              title={r.is_active ? 'Vô hiệu hóa tài liệu khỏi AI' : 'Kích hoạt tài liệu cho AI'}
            >
              <Power className="w-3 h-3" /> {r.is_active ? 'Vô hiệu hóa' : 'Kích hoạt'}
            </button>
            <button
              type="button"
              disabled={isBusy}
              onClick={() => void handleReindex(r)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-brand-border bg-white text-slate-700 text-[11px] font-medium hover:bg-slate-50 disabled:opacity-40"
              title="Đánh chỉ mục lại (tách đoạn & tạo embedding mới)"
            >
              <RefreshCw className={`w-3 h-3 ${isBusy ? 'animate-spin' : ''}`} /> Re-index
            </button>
            <button
              type="button"
              disabled={isBusy}
              onClick={() => handleStartReupload(r)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-blue-200 bg-blue-50 text-brand-blue text-[11px] font-medium hover:bg-blue-100 disabled:opacity-40"
              title="Tải lên phiên bản mới thay thế tài liệu này"
            >
              <RotateCcw className="w-3 h-3" /> Tải lại
            </button>
            <button
              type="button"
              disabled={isBusy}
              onClick={() => setDeleteTarget(r)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-red-200 bg-red-50 text-brand-red text-[11px] font-medium hover:bg-red-100 disabled:opacity-40"
              title="Xóa tài liệu và toàn bộ chunks"
            >
              <Trash2 className="w-3 h-3" /> Xóa
            </button>
          </div>
        );
      },
    },
  ];

  return (
    <div className="space-y-5">
      {/* Header Banner */}
      <div className="rounded-card border border-brand-border bg-white p-5 shadow-sm flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-10 h-10 rounded-xl bg-brand-blue/10 text-brand-blue flex items-center justify-center shrink-0">
            <BookOpen className="w-5 h-5" />
          </div>
          <div className="min-w-0">
            <h2 className="text-lg font-bold text-slate-900">Kho tri thức RAG (Nội quy &amp; Chính sách)</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Tải lên PDF/DOCX/TXT/MD, kiểm duyệt định dạng thực tế, theo dõi chunks &amp; embedding, kích hoạt/vô hiệu hóa và quản trị vòng đời tài liệu AI.
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void loadDocs()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-brand-border bg-white text-slate-700 text-xs font-medium hover:bg-slate-50 disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} /> Làm mới
        </button>
      </div>

      {/* KPI Row */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiCard
          title="Tổng tài liệu RAG"
          value={summaryStats.total}
          subtitle="PDF · DOCX · TXT · MD"
          icon={<BookOpen className="w-4 h-4" />}
          tone="blue"
        />
        <KpiCard
          title="Đang hoạt động"
          value={summaryStats.active}
          subtitle="Được Trợ lý AI tra cứu"
          icon={<CheckCircle2 className="w-4 h-4" />}
          tone="green"
        />
        <KpiCard
          title="Tổng đoạn tri thức (Chunks)"
          value={summaryStats.totalChunks}
          subtitle="Đã tách cấu trúc & nhúng vector"
          icon={<Layers className="w-4 h-4" />}
          tone="teal"
        />
        <KpiCard
          title="Lưu trữ / Lỗi xử lý"
          value={`${summaryStats.archived} / ${summaryStats.failed}`}
          subtitle="Tạm ngưng tra cứu / cần xử lý"
          icon={<AlertTriangle className="w-4 h-4" />}
          tone={summaryStats.failed > 0 ? 'red' : 'amber'}
        />
      </div>

      {/* Upload & Drag-Drop Section */}
      <form
        onSubmit={handleUploadSubmit}
        data-testid="rag-upload-form"
        className="rounded-card border border-brand-border bg-white p-5 shadow-sm space-y-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-brand-border pb-3">
          <div className="flex items-center gap-2">
            <UploadCloud className="w-4 h-4 text-brand-blue" />
            <h3 className="text-sm font-bold text-slate-900">
              {supersedesDoc
                ? `Tải lên phiên bản mới thay thế "${supersedesDoc.title}" (#${supersedesDoc.document_id})`
                : 'Tải lên tài liệu mới vào Kho RAG'}
            </h3>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => {
                setUploadTab('file');
                setFileValidationError(null);
              }}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                uploadTab === 'file'
                  ? 'bg-brand-blue text-white'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
              }`}
            >
              Tải tệp (PDF, DOCX, TXT, MD)
            </button>
            <button
              type="button"
              onClick={() => {
                setUploadTab('text');
                setFileValidationError(null);
              }}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                uploadTab === 'text'
                  ? 'bg-brand-blue text-white'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
              }`}
            >
              Dán văn bản / Markdown
            </button>
          </div>
        </div>

        {supersedesDoc && (
          <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 rounded-xl bg-blue-50 border border-blue-200 text-xs text-blue-900">
            <span>
              Đang tải lên phiên bản mới thay thế <strong>{supersedesDoc.title}</strong> (
              {supersedesDoc.version_label || 'v1.0'}). Phiên bản cũ sẽ tự động chuyển sang lưu trữ sau khi đánh chỉ mục thành công.
            </span>
            <button
              type="button"
              onClick={resetUploadForm}
              className="text-xs font-semibold text-brand-blue hover:underline"
            >
              Hủy chế độ tải lại
            </button>
          </div>
        )}

        {uploadTab === 'file' ? (
          <div
            data-testid="rag-dropzone"
            onDragEnter={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={(e) => {
              e.preventDefault();
              setDragActive(false);
            }}
            onDrop={handleDrop}
            onClick={() => fileInputRef.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                fileInputRef.current?.click();
              }
            }}
            className={`rounded-xl border-2 border-dashed p-5 text-center transition-colors cursor-pointer ${
              dragActive
                ? 'border-brand-blue bg-blue-50/70'
                : selectedFile
                  ? 'border-emerald-300 bg-emerald-50/40'
                  : 'border-slate-300 bg-slate-50/50 hover:border-brand-blue/60 hover:bg-blue-50/30'
            }`}
          >
            <input
              ref={fileInputRef}
              data-testid="rag-file-input"
              type="file"
              accept=".pdf,.docx,.txt,.md"
              className="hidden"
              onChange={(e) => handlePickedFile(e.target.files?.[0] || null)}
            />
            {selectedFile ? (
              <div className="flex flex-col sm:flex-row items-center justify-center gap-3 text-xs">
                <div className="w-10 h-10 rounded-xl bg-emerald-100 text-emerald-700 flex items-center justify-center shrink-0">
                  <FileText className="w-5 h-5" />
                </div>
                <div className="text-center sm:text-left min-w-0">
                  <p className="font-semibold text-slate-900 break-all">{selectedFile.name}</p>
                  <p className="text-[11px] text-slate-500">
                    {formatFileSize(selectedFile.size)} · Sẵn sàng trích xuất &amp; đánh chỉ mục
                  </p>
                </div>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    handlePickedFile(null);
                    if (fileInputRef.current) fileInputRef.current.value = '';
                  }}
                  className="px-2.5 py-1 rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 text-[11px] font-medium"
                >
                  Đổi tệp
                </button>
              </div>
            ) : (
              <div className="space-y-1.5">
                <Upload className="w-7 h-7 text-brand-blue mx-auto" />
                <p className="text-xs font-semibold text-slate-800">
                  Kéo thả tài liệu vào đây hoặc <span className="text-brand-blue underline">chọn tệp từ máy tính</span>
                </p>
                <p className="text-[11px] text-slate-500">
                  Hỗ trợ: <strong>PDF, DOCX, TXT, MD</strong> · Dung lượng tối đa <strong>10 MB</strong> · Tự động kiểm tra định dạng thực tế &amp; lọc Prompt Injection
                </p>
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-3 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label htmlFor="rag-text-filename" className="block font-medium text-slate-700 mb-1">
                  Tên tệp (.md / .txt) *
                </label>
                <input
                  id="rag-text-filename"
                  value={textFileName}
                  onChange={(e) => setTextFileName(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-brand-border"
                />
              </div>
            </div>
            <div>
              <label htmlFor="rag-text-content" className="block font-medium text-slate-700 mb-1">
                Nội dung văn bản / Markdown *
              </label>
              <textarea
                id="rag-text-content"
                rows={5}
                value={textContent}
                onChange={(e) => setTextContent(e.target.value)}
                placeholder="Dán nội dung điều khoản, nội quy hoặc chính sách nhân sự..."
                className="w-full px-3 py-2 rounded-lg border border-brand-border font-mono text-xs"
              />
            </div>
          </div>
        )}

        {/* Metadata fields */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
          <div className="sm:col-span-2">
            <label htmlFor="rag-title-input" className="block font-medium text-slate-700 mb-1">
              Tiêu đề tài liệu *
            </label>
            <input
              id="rag-title-input"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="VD: Quy định nghỉ phép và tăng ca 2026"
              className="w-full px-3 py-2 rounded-lg border border-brand-border focus:outline-none focus:border-brand-blue"
            />
          </div>
          <div>
            <label htmlFor="rag-doctype-select" className="block font-medium text-slate-700 mb-1">
              Phân loại
            </label>
            <select
              id="rag-doctype-select"
              value={documentType}
              onChange={(e) => setDocumentType(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-brand-border bg-white"
            >
              <option value="policy">Nội quy lao động</option>
              <option value="attendance_policy">Quy chế chấm công</option>
              <option value="anomaly_guide">Quy tắc R1–R8</option>
              <option value="hr_handbook">Sổ tay nhân sự</option>
              <option value="other">Tài liệu khác</option>
            </select>
          </div>
          <div>
            <label htmlFor="rag-version-input" className="block font-medium text-slate-700 mb-1">
              Phiên bản
            </label>
            <input
              id="rag-version-input"
              value={versionLabel}
              onChange={(e) => setVersionLabel(e.target.value)}
              placeholder="v1.0"
              className="w-full px-3 py-2 rounded-lg border border-brand-border"
            />
          </div>
          <div>
            <label htmlFor="rag-visibility-select" className="block font-medium text-slate-700 mb-1">
              Phạm vi tra cứu AI
            </label>
            <select
              id="rag-visibility-select"
              value={visibility}
              onChange={(e) => setVisibility(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-brand-border bg-white"
            >
              <option value="all">Toàn công ty</option>
              <option value="manager_up">Từ Trưởng phòng trở lên</option>
              <option value="hr_exec_only">HR &amp; Ban lãnh đạo</option>
              <option value="hr_only">Chỉ bộ phận Nhân sự (HR)</option>
            </select>
          </div>
          <div>
            <label htmlFor="rag-eff-from" className="block font-medium text-slate-700 mb-1">
              Hiệu lực từ (tùy chọn)
            </label>
            <input
              id="rag-eff-from"
              type="date"
              value={effectiveFrom}
              onChange={(e) => setEffectiveFrom(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-brand-border"
            />
          </div>
          <div>
            <label htmlFor="rag-eff-to" className="block font-medium text-slate-700 mb-1">
              Hiệu lực đến (tùy chọn)
            </label>
            <input
              id="rag-eff-to"
              type="date"
              value={effectiveTo}
              onChange={(e) => setEffectiveTo(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-brand-border"
            />
          </div>
          <div className="flex items-end justify-end gap-2">
            <button
              type="submit"
              disabled={uploading}
              className="w-full sm:w-auto inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg bg-brand-blue text-white text-xs font-semibold hover:bg-blue-700 disabled:opacity-50"
            >
              {uploading ? (
                <>
                  <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                  <span>Đang xử lý &amp; Index...</span>
                </>
              ) : (
                <>
                  <UploadCloud className="w-3.5 h-3.5" />
                  <span>Tải lên &amp; Đánh chỉ mục</span>
                </>
              )}
            </button>
          </div>
        </div>

        {fileValidationError && (
          <div
            role="alert"
            data-testid="rag-upload-error"
            className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-brand-red"
          >
            <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
            <span>{fileValidationError}</span>
          </div>
        )}
      </form>

      {/* Search & Filter Bar */}
      <FilterBar
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder="Tìm theo tên tài liệu, tên tệp, phiên bản hoặc người tải..."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Lọc theo trạng thái"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="px-3 py-2 rounded-lg border border-brand-border bg-white text-xs text-slate-700"
            >
              <option value="all">Tất cả trạng thái</option>
              <option value="active">Đang hoạt động</option>
              <option value="archived">Đã vô hiệu hóa / Lưu trữ</option>
              <option value="processing">Đang xử lý</option>
              <option value="failed">Lỗi xử lý</option>
            </select>
            <select
              aria-label="Lọc theo loại file"
              value={fileTypeFilter}
              onChange={(e) => setFileTypeFilter(e.target.value)}
              className="px-3 py-2 rounded-lg border border-brand-border bg-white text-xs text-slate-700"
            >
              <option value="all">Tất cả định dạng</option>
              <option value="PDF">PDF</option>
              <option value="DOCX">DOCX</option>
              <option value="TXT">TXT</option>
              <option value="MD">MD</option>
            </select>
            <select
              aria-label="Lọc theo phân loại"
              value={docTypeFilter}
              onChange={(e) => setDocTypeFilter(e.target.value)}
              className="px-3 py-2 rounded-lg border border-brand-border bg-white text-xs text-slate-700"
            >
              <option value="all">Tất cả phân loại</option>
              <option value="policy">Nội quy lao động</option>
              <option value="attendance_policy">Quy chế chấm công</option>
              <option value="anomaly_guide">Quy tắc R1–R8</option>
              <option value="hr_handbook">Sổ tay nhân sự</option>
              <option value="other">Tài liệu khác</option>
            </select>
          </div>
        }
      />

      {/* Document List Table */}
      {loading && <LoadingSkeleton rows={4} />}
      {!loading && error && <ErrorState message={error} onRetry={() => void loadDocs()} />}
      {!loading && !error && (
        <DataTable
          columns={columns}
          data={filteredDocs}
          rowKey={(r) => String(r.document_id)}
          emptyTitle="Không tìm thấy tài liệu RAG phù hợp"
          emptyDescription="Hãy tải lên tệp PDF, DOCX, TXT, MD hoặc thay đổi điều kiện lọc."
        />
      )}

      {/* Document Detail & Chunks Modal */}
      {detailDocId !== null && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-3 sm:p-4"
          onClick={() => setDetailDocId(null)}
        >
          <div
            role="dialog"
            aria-label="Chi tiết tài liệu RAG"
            data-testid="rag-detail-modal"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-4xl max-h-[90vh] rounded-card border border-brand-border bg-white shadow-2xl flex flex-col overflow-hidden"
          >
            {/* Modal Header */}
            <div className="px-5 py-4 border-b border-brand-border flex items-start justify-between gap-3 bg-slate-50/80">
              <div className="min-w-0 space-y-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <h3 className="text-base font-bold text-slate-900 break-words">
                    {detailData ? detailData.title : `Tài liệu #${detailDocId}`}
                  </h3>
                  {detailData && renderFileTypeBadge(detailData.file_type)}
                  {detailData && renderProcessingBadge(detailData)}
                  {detailData && (
                    <StatusBadge
                      label={detailData.is_active ? 'Đang hoạt động' : 'Đã vô hiệu hóa'}
                      variant={detailData.is_active ? 'approved' : 'dismissed'}
                    />
                  )}
                </div>
                {detailData && (
                  <p className="text-xs text-slate-500 font-mono break-all">
                    {detailData.original_file_name} · Phiên bản {detailData.version_label || 'v1.0'}
                  </p>
                )}
              </div>
              <button
                type="button"
                aria-label="Đóng chi tiết tài liệu"
                onClick={() => setDetailDocId(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200/60"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Modal Body */}
            <div className="flex-1 overflow-y-auto p-5 space-y-4">
              {detailLoading && <LoadingSkeleton rows={4} />}
              {!detailLoading && detailError && (
                <ErrorState message={detailError} onRetry={() => void loadDetail(detailDocId)} />
              )}
              {!detailLoading && !detailError && detailData && (
                <>
                  {detailData.processing_error && (
                    <div
                      data-testid="rag-detail-error-banner"
                      className="rounded-xl border border-red-200 bg-red-50 p-3.5 text-xs text-brand-red flex items-start gap-2.5"
                    >
                      <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                      <div>
                        <p className="font-semibold">Lỗi xử lý / đánh chỉ mục:</p>
                        <p className="mt-0.5 break-words">{detailData.processing_error}</p>
                      </div>
                    </div>
                  )}

                  {detailData.injection_flagged_chunks > 0 && (
                    <div className="rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900 flex items-start gap-2.5">
                      <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5 text-amber-700" />
                      <span>
                        Hệ thống bảo mật RAG đã phát hiện <strong>{detailData.injection_flagged_chunks}</strong> đoạn có dấu hiệu Prompt Injection (cách ly hoàn toàn: {detailData.quarantined_chunks}) và tự động lọc sạch trước khi nhúng vector.
                      </span>
                    </div>
                  )}

                  {/* Metadata Info Grid */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                    <div className="rounded-xl border border-brand-border bg-slate-50/70 p-3">
                      <p className="text-[11px] text-slate-500">Người tải lên</p>
                      <p className="font-semibold text-slate-900 mt-0.5 truncate">
                        {detailData.uploaded_by_name || detailData.uploaded_by_username || 'Hệ thống'}
                      </p>
                    </div>
                    <div className="rounded-xl border border-brand-border bg-slate-50/70 p-3">
                      <p className="text-[11px] text-slate-500">Ngày tải / Index</p>
                      <p className="font-semibold text-slate-900 mt-0.5">
                        {formatDateTimeShort(detailData.uploaded_at)}
                      </p>
                    </div>
                    <div className="rounded-xl border border-brand-border bg-slate-50/70 p-3">
                      <p className="text-[11px] text-slate-500">Embedding / Chunks</p>
                      <p className="font-semibold text-slate-900 mt-0.5 truncate">
                        {detailData.chunk_count} đoạn · {detailData.embedding_model || 'Chưa nhúng'}
                      </p>
                    </div>
                    <div className="rounded-xl border border-brand-border bg-slate-50/70 p-3">
                      <p className="text-[11px] text-slate-500">Phạm vi AI &amp; Kích thước</p>
                      <p className="font-semibold text-slate-900 mt-0.5 truncate">
                        {VISIBILITY_LABELS[detailData.visibility] || detailData.visibility} · {formatFileSize(detailData.byte_size)}
                      </p>
                    </div>
                  </div>

                  {/* Detail Tabs */}
                  <div className="flex items-center gap-2 border-b border-brand-border pb-2.5">
                    <button
                      type="button"
                      onClick={() => setDetailTab('chunks')}
                      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
                        detailTab === 'chunks'
                          ? 'bg-brand-blue text-white'
                          : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                      }`}
                    >
                      <Layers className="w-3.5 h-3.5" /> Danh sách Chunks ({detailData.chunks.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setDetailTab('content')}
                      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
                        detailTab === 'content'
                          ? 'bg-brand-blue text-white'
                          : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                      }`}
                    >
                      <FileCode2 className="w-3.5 h-3.5" /> Nội dung trích xuất ({detailData.char_count} ký tự)
                    </button>
                  </div>

                  {detailTab === 'chunks' ? (
                    <div data-testid="rag-chunks-list" className="space-y-2.5">
                      {detailData.chunks.length === 0 ? (
                        <p className="text-xs text-slate-500 py-6 text-center">
                          Chưa có đoạn tri thức (chunk) nào cho tài liệu này.
                        </p>
                      ) : (
                        detailData.chunks.map((ch) => {
                          const sectionTitle =
                            typeof ch.metadata?.section_title === 'string' ? ch.metadata.section_title : null;
                          const flagged = Boolean(ch.metadata?.injection_flagged);
                          return (
                            <div
                              key={ch.chunk_id}
                              className="rounded-xl border border-brand-border bg-white p-3.5 space-y-2"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                                <div className="flex items-center gap-2 flex-wrap">
                                  <span className="px-2 py-0.5 rounded bg-blue-50 text-brand-blue font-bold">
                                    Chunk #{ch.chunk_index + 1}
                                  </span>
                                  {sectionTitle && (
                                    <span className="font-semibold text-slate-800">{sectionTitle}</span>
                                  )}
                                </div>
                                <div className="flex items-center gap-2">
                                  {flagged && <StatusBadge label="Đã lọc Injection" variant="medium" />}
                                  <StatusBadge
                                    label={
                                      ch.has_embedding
                                        ? `Vector ${ch.embedding_dim || ''}d`
                                        : 'Chưa có vector'
                                    }
                                    variant={ch.has_embedding ? 'approved' : 'pending'}
                                  />
                                </div>
                              </div>
                              <p className="text-xs text-slate-700 whitespace-pre-wrap leading-relaxed break-words">
                                {ch.content}
                              </p>
                            </div>
                          );
                        })
                      )}
                    </div>
                  ) : (
                    <div data-testid="rag-extracted-content" className="rounded-xl border border-brand-border bg-slate-50 p-4">
                      {detailData.source_content ? (
                        <pre className="text-xs text-slate-800 whitespace-pre-wrap font-sans leading-relaxed break-words max-h-[420px] overflow-y-auto">
                          {detailData.source_content}
                        </pre>
                      ) : (
                        <p className="text-xs text-slate-500 text-center py-4">
                          Không có nội dung trích xuất.
                        </p>
                      )}
                    </div>
                  )}
                </>
              )}
            </div>

            {/* Modal Footer */}
            {detailData && (
              <div className="px-5 py-3 border-t border-brand-border bg-slate-50/80 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 flex-wrap">
                  <button
                    type="button"
                    disabled={busyDocId === detailData.document_id}
                    onClick={() => void handleReindex(detailData)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-brand-border bg-white text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                  >
                    <RefreshCw className="w-3.5 h-3.5" /> Re-index
                  </button>
                  <button
                    type="button"
                    disabled={
                      busyDocId === detailData.document_id ||
                      (!detailData.is_active && (detailData.status === 'failed' || detailData.chunk_count === 0))
                    }
                    onClick={() => void handleToggleActive(detailData)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-brand-border bg-white text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                  >
                    <Power className="w-3.5 h-3.5" /> {detailData.is_active ? 'Vô hiệu hóa' : 'Kích hoạt'}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleStartReupload(detailData)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-blue-200 bg-blue-50 text-xs font-medium text-brand-blue hover:bg-blue-100"
                  >
                    <RotateCcw className="w-3.5 h-3.5" /> Tải phiên bản mới
                  </button>
                </div>
                <button
                  type="button"
                  onClick={() => setDetailDocId(null)}
                  className="px-4 py-1.5 rounded-lg bg-slate-800 text-white text-xs font-semibold hover:bg-slate-900"
                >
                  Đóng
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Safe Delete Confirmation Modal */}
      <ConfirmModal
        isOpen={deleteTarget !== null}
        title="Xác nhận xóa tài liệu RAG"
        description={
          deleteTarget
            ? `Bạn có chắc chắn muốn xóa vĩnh viễn tài liệu "${deleteTarget.title}" (${deleteTarget.original_file_name}) cùng toàn bộ ${deleteTarget.chunk_count} đoạn tri thức (chunks) liên kết? Thao tác này không thể hoàn tác.`
            : ''
        }
        confirmLabel="Xóa vĩnh viễn"
        cancelLabel="Hủy"
        isDanger
        isLoading={deleting}
        onConfirm={() => void handleConfirmDelete()}
        onCancel={() => {
          if (!deleting) setDeleteTarget(null);
        }}
      />
    </div>
  );
};
