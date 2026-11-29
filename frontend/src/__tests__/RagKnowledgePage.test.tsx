import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AuthProvider, AuthUser } from '../context/AuthContext';
import { DEFAULT_ROLE_PERMISSIONS } from '../config/navigation';
import { RagKnowledgePage, RagDocRow } from '../pages/RagKnowledgePage';

const ADMIN_USER: AuthUser = {
  user_id: 'USR-ADMIN-01',
  username: 'admin@company.vn',
  employee_id: 'NV080',
  full_name: 'Nguyễn Hải Đăng',
  role: 'admin',
  department_id: 'DEPT_OPS',
  department_name: 'Vận hành',
  position: 'Quản trị viên Hệ thống',
  manager_id: null,
  manager_name: null,
  start_date: '2024-01-01',
  annual_leave_balance: 12,
  used_annual_leave: 0,
  remaining_annual_leave: 12,
  employment_status: 'active',
  email: 'admin@company.vn',
  phone: '0901234567',
  must_change_password: false,
  permissions: DEFAULT_ROLE_PERMISSIONS.admin,
  allowed_screens: [],
};

const SAMPLE_DOCS: RagDocRow[] = [
  {
    document_id: 1,
    title: 'Nội quy lao động Công ty 2026',
    original_file_name: 'noi_quy_lao_dong_2026.md',
    file_type: 'MD',
    document_type: 'policy',
    version_label: 'v2.0',
    status: 'active',
    is_current: true,
    is_active: true,
    visibility: 'all',
    effective_from: '2026-01-01',
    effective_to: null,
    supersedes_document_id: null,
    uploaded_by_username: 'admin@company.vn',
    uploaded_by_name: 'Nguyễn Hải Đăng',
    uploaded_at: '2026-11-28 06:19:55',
    processed_at: '2026-11-28 16:27:00',
    chunk_count: 7,
    byte_size: 4250,
    page_count: 1,
    indexing_state: 'indexed',
    processing_error: null,
    embedding_model: 'local_ngram_v1_256d',
    embedding_dim: 256,
    injection_flagged_chunks: 0,
    quarantined_chunks: 0,
  },
  {
    document_id: 2,
    title: 'Chính sách công tác phí 2026',
    original_file_name: 'cong_tac_phi_2026.pdf',
    file_type: 'PDF',
    document_type: 'hr_handbook',
    version_label: 'v1.0',
    status: 'archived',
    is_current: false,
    is_active: false,
    visibility: 'manager_up',
    effective_from: '2026-01-01',
    effective_to: null,
    supersedes_document_id: null,
    uploaded_by_username: 'hr@company.vn',
    uploaded_by_name: 'Nguyễn Thị Mai',
    uploaded_at: '2026-11-28 08:10:00',
    processed_at: '2026-11-28 08:11:00',
    chunk_count: 4,
    byte_size: 81920,
    page_count: 3,
    indexing_state: 'indexed',
    processing_error: null,
    embedding_model: 'local_ngram_v1_256d',
    embedding_dim: 256,
    injection_flagged_chunks: 0,
    quarantined_chunks: 0,
  },
];

function renderPage() {
  return render(
    <AuthProvider initialTestUser={ADMIN_USER}>
      <MemoryRouter initialEntries={['/admin/rag']}>
        <RagKnowledgePage />
      </MemoryRouter>
    </AuthProvider>
  );
}

describe('Sprint 4 – RagKnowledgePage Complete Management UI', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('renders document table with metadata columns, search, and file/status filters', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ total: SAMPLE_DOCS.length, items: SAMPLE_DOCS }),
      })
    );

    renderPage();

    expect(await screen.findByText('Nội quy lao động Công ty 2026')).toBeInTheDocument();
    expect(screen.getByText('Chính sách công tác phí 2026')).toBeInTheDocument();
    expect(screen.getByText('Nguyễn Hải Đăng')).toBeInTheDocument();
    expect(screen.getByText('Nguyễn Thị Mai')).toBeInTheDocument();

    // Filter by file type = PDF
    fireEvent.change(screen.getByLabelText('Lọc theo loại file'), { target: { value: 'PDF' } });
    expect(screen.queryByText('Nội quy lao động Công ty 2026')).not.toBeInTheDocument();
    expect(screen.getByText('Chính sách công tác phí 2026')).toBeInTheDocument();

    // Reset file type and search by keyword
    fireEvent.change(screen.getByLabelText('Lọc theo loại file'), { target: { value: 'all' } });
    fireEvent.change(screen.getByPlaceholderText(/Tìm theo tên tài liệu/i), { target: { value: 'Nội quy' } });
    expect(screen.getByText('Nội quy lao động Công ty 2026')).toBeInTheDocument();
    expect(screen.queryByText('Chính sách công tác phí 2026')).not.toBeInTheDocument();
  });

  it('validates invalid file types client-side and uploads valid PDF via FormData', async () => {
    let uploadedFormData: FormData | null = null;
    const docsState = [...SAMPLE_DOCS];

    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url.includes('/rag/documents/upload') && method === 'POST') {
        uploadedFormData = init?.body as FormData;
        return {
          ok: true,
          status: 201,
          json: async () => ({ status: 'ok', document_id: 9, title: 'Quy chế đào tạo', chunk_count: 3 }),
        };
      }
      return { ok: true, status: 200, json: async () => ({ total: docsState.length, items: docsState }) };
    });
    vi.stubGlobal('fetch', fetchMock);

    renderPage();
    await screen.findByText('Nội quy lao động Công ty 2026');

    // Invalid extension rejected cleanly before network call
    const badFile = new File(['MZ binary'], 'bad.exe', { type: 'application/octet-stream' });
    fireEvent.change(screen.getByTestId('rag-file-input'), { target: { files: [badFile] } });
    expect(screen.getByTestId('rag-upload-error')).toHaveTextContent(/không được hỗ trợ/i);

    // Drag-drop valid PDF auto-fills title and submits FormData to /rag/documents/upload
    const goodPdf = new File(['%PDF-1.4 valid content'], 'quy_che_dao_tao.pdf', { type: 'application/pdf' });
    fireEvent.drop(screen.getByTestId('rag-dropzone'), {
      dataTransfer: { files: [goodPdf] },
    });

    expect(screen.getByDisplayValue('quy che dao tao')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Tiêu đề tài liệu/i), { target: { value: 'Quy chế đào tạo' } });
    fireEvent.submit(screen.getByTestId('rag-upload-form'));

    await waitFor(() => expect(uploadedFormData).not.toBeNull());
    expect(uploadedFormData!.get('title')).toBe('Quy chế đào tạo');
    expect((uploadedFormData!.get('file') as File).name).toBe('quy_che_dao_tao.pdf');
  });

  it('opens detail modal showing chunks, extracted text, and error banner if present', async () => {
    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/rag/documents/1')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ...SAMPLE_DOCS[0],
            checksum_sha256: 'abc123',
            char_count: 120,
            source_content: 'Điều 1. Giờ làm việc chuẩn từ 08:30 đến 17:30 hàng ngày.',
            processing_error: 'Cảnh báo thử nghiệm lỗi trích xuất',
            metadata: {},
            chunks: [
              {
                chunk_id: 11,
                document_id: 1,
                chunk_index: 0,
                content: 'Giờ làm việc chuẩn từ 08:30 đến 17:30, ân hạn đi muộn 5 phút.',
                embedding_model: 'local_ngram_v1_256d',
                embedding_dim: 256,
                has_embedding: true,
                metadata: { section_title: 'Điều 1. Giờ làm việc' },
                created_at: '2026-11-28 16:27:00',
              },
            ],
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({ total: SAMPLE_DOCS.length, items: SAMPLE_DOCS }) };
    });
    vi.stubGlobal('fetch', fetchMock);

    renderPage();
    await screen.findByText('Nội quy lao động Công ty 2026');

    const detailButtons = screen.getAllByRole('button', { name: /Chi tiết/i });
    fireEvent.click(detailButtons[0]);

    const modal = await screen.findByTestId('rag-detail-modal');
    expect(within(modal).getByTestId('rag-detail-error-banner')).toHaveTextContent(
      'Cảnh báo thử nghiệm lỗi trích xuất'
    );
    expect(within(modal).getByTestId('rag-chunks-list')).toHaveTextContent('Chunk #1');
    expect(within(modal).getByTestId('rag-chunks-list')).toHaveTextContent('Điều 1. Giờ làm việc');

    // Switch to extracted content tab
    fireEvent.click(within(modal).getByRole('button', { name: /Nội dung trích xuất/i }));
    expect(within(modal).getByTestId('rag-extracted-content')).toHaveTextContent(
      'Điều 1. Giờ làm việc chuẩn từ 08:30 đến 17:30'
    );
  });

  it('toggles active status and requires confirmation modal before deleting document', async () => {
    const calls: Array<{ url: string; method: string; body?: string }> = [];
    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      calls.push({ url, method, body: typeof init?.body === 'string' ? init.body : undefined });
      if (url.includes('/rag/documents/1/status') && method === 'PATCH') {
        return { ok: true, status: 200, json: async () => ({ status: 'ok', document_id: 1, is_active: false }) };
      }
      if (url.endsWith('/rag/documents/1') && method === 'DELETE') {
        return { ok: true, status: 200, json: async () => ({ status: 'ok', deleted_document_id: 1, deleted_chunks: 7 }) };
      }
      return { ok: true, status: 200, json: async () => ({ total: SAMPLE_DOCS.length, items: SAMPLE_DOCS }) };
    });
    vi.stubGlobal('fetch', fetchMock);

    renderPage();
    await screen.findByText('Nội quy lao động Công ty 2026');

    // Toggle deactivate
    fireEvent.click(screen.getByRole('button', { name: /Vô hiệu hóa/i }));
    await waitFor(() =>
      expect(calls.some((c) => c.url.includes('/rag/documents/1/status') && c.method === 'PATCH')).toBe(true)
    );

    // Click Xóa -> opens ConfirmModal, must NOT call DELETE yet
    const delButtons = screen.getAllByRole('button', { name: /^Xóa$/i });
    fireEvent.click(delButtons[0]);
    expect(screen.getByText('Xác nhận xóa tài liệu RAG')).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);

    // Confirm delete -> sends DELETE /rag/documents/1
    fireEvent.click(screen.getByRole('button', { name: 'Xóa vĩnh viễn' }));
    await waitFor(() =>
      expect(calls.some((c) => c.url.endsWith('/rag/documents/1') && c.method === 'DELETE')).toBe(true)
    );
  });
});
