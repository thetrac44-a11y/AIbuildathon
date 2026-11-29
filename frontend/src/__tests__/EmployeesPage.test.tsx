import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AuthProvider, AuthUser } from '../context/AuthContext';
import { EmployeesPage } from '../pages/EmployeesPage';
import { DEFAULT_ROLE_PERMISSIONS } from '../config/navigation';

const HR_USER: AuthUser = {
  user_id: 'USR002',
  username: 'hr@company.vn',
  employee_id: 'NV002',
  full_name: 'Nguyễn Thị Mai',
  role: 'hr',
  department_id: 'DEPT_HR',
  department_name: 'Nhân sự',
  position: 'Trưởng phòng Nhân sự',
  manager_id: null,
  manager_name: null,
  start_date: '2024-01-01',
  annual_leave_balance: 12,
  used_annual_leave: 0,
  remaining_annual_leave: 12,
  employment_status: 'active',
  email: 'hr@company.vn',
  phone: '0901000002',
  must_change_password: false,
  permissions: DEFAULT_ROLE_PERMISSIONS.hr,
  allowed_screens: ['dashboard', 'employees', 'accounts', 'profile'],
};

const DEPARTMENTS_FIXTURE = [
  { department_id: 'DEPT_SALES', name: 'Kinh doanh' },
  { department_id: 'DEPT_TECH', name: 'Kỹ thuật' },
  { department_id: 'DEPT_HR', name: 'Nhân sự' },
];

const MANAGERS_FIXTURE = [
  {
    employee_id: 'NV001',
    full_name: 'Nguyễn Văn Bình',
    position: 'Trưởng phòng Kinh doanh',
    department_id: 'DEPT_SALES',
    department_name: 'Kinh doanh',
    role: 'manager',
  },
  {
    employee_id: 'NV003',
    full_name: 'Trần Quốc Hùng',
    position: 'Trưởng phòng Kỹ thuật',
    department_id: 'DEPT_TECH',
    department_name: 'Kỹ thuật',
    role: 'manager',
  },
  {
    employee_id: 'NV079',
    full_name: 'Trần Minh Quang',
    position: 'Giám đốc Điều hành',
    department_id: 'DEPT_OPS',
    department_name: 'Vận hành',
    role: 'executive',
  },
];

const EMPLOYEES_FIXTURE = [
  {
    employee_id: 'NV001',
    full_name: 'Nguyễn Văn Bình',
    department_id: 'DEPT_SALES',
    department_name: 'Kinh doanh',
    position: 'Trưởng phòng Kinh doanh',
    manager_id: 'NV079',
    manager_name: 'Trần Minh Quang',
    start_date: '2024-01-01',
    annual_leave_balance: 12,
    used_annual_leave: 0,
    remaining_annual_leave: 12,
    role: 'manager',
    employment_status: 'active',
    email: 'manager.sales@company.vn',
    phone: '0901000001',
  },
  {
    employee_id: 'NV007',
    full_name: 'Nguyễn Văn An',
    department_id: 'DEPT_SALES',
    department_name: 'Kinh doanh',
    position: 'Chuyên viên Kinh doanh',
    manager_id: 'NV001',
    manager_name: 'Nguyễn Văn Bình',
    start_date: '2024-06-01',
    annual_leave_balance: 12,
    used_annual_leave: 2,
    remaining_annual_leave: 10,
    role: 'employee',
    employment_status: 'active',
    email: 'nv007@company.vn',
    phone: '0901000007',
  },
  {
    employee_id: 'NV080',
    full_name: 'Nguyễn Hải Đăng',
    department_id: 'DEPT_OPS',
    department_name: 'Vận hành',
    position: 'Quản trị viên Hệ thống',
    manager_id: null,
    manager_name: null,
    start_date: '2023-01-01',
    annual_leave_balance: 12,
    used_annual_leave: 0,
    remaining_annual_leave: 12,
    role: 'admin',
    employment_status: 'active',
    email: 'admin@company.vn',
    phone: '0901000080',
  },
];

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('Sprint 2 – EmployeesPage Enhanced Form (Auto ID, Job Title vs Role, Direct Manager Dropdown)', () => {
  let postPayloads: Record<string, unknown>[];
  let patchPayloads: { url: string; body: Record<string, unknown> }[];

  beforeEach(() => {
    vi.restoreAllMocks();
    postPayloads = [];
    patchPayloads = [];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.includes('/departments')) {
        return jsonResponse({ items: DEPARTMENTS_FIXTURE });
      }
      if (url.includes('/employees/next-id')) {
        return jsonResponse({
          next_employee_id: 'NV081',
          prefix: 'NV',
          next_number: 81,
          auto_assigned: true,
        });
      }
      if (url.includes('/employees/managers')) {
        const parsed = new URL(url, 'http://localhost');
        const excluded = parsed.searchParams.get('exclude_employee_id');
        const filtered = excluded
          ? MANAGERS_FIXTURE.filter((m) => m.employee_id !== excluded)
          : MANAGERS_FIXTURE;
        return jsonResponse({ total: filtered.length, items: filtered });
      }
      if (url.includes('/employees') && method === 'POST') {
        const parsedBody = JSON.parse(String(init?.body || '{}'));
        postPayloads.push(parsedBody);
        return jsonResponse({ status: 'ok', employee_id: 'NV081', auto_generated: true }, 201);
      }
      if (url.includes('/employees/') && method === 'PATCH') {
        const parsedBody = JSON.parse(String(init?.body || '{}'));
        patchPayloads.push({ url, body: parsedBody });
        return jsonResponse({ status: 'ok', employee: EMPLOYEES_FIXTURE[0] });
      }
      if (url.includes('/employees')) {
        return jsonResponse({ total: EMPLOYEES_FIXTURE.length, can_edit: true, items: EMPLOYEES_FIXTURE });
      }
      return jsonResponse({});
    });
  });

  const renderPage = () =>
    render(
      <AuthProvider initialTestUser={HR_USER}>
        <MemoryRouter initialEntries={['/admin/employees']}>
          <EmployeesPage />
        </MemoryRouter>
      </AuthProvider>
    );

  it('1. Auto-loads readonly NV081 with "Tự động cấp" badge and submits POST without employee_id', async () => {
    renderPage();
    const addBtn = await screen.findByRole('button', { name: /Thêm nhân viên/i });
    fireEvent.click(addBtn);

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Tự động cấp')).toBeInTheDocument();

    const empIdInput = within(dialog).getByLabelText('Mã nhân viên') as HTMLInputElement;
    await waitFor(() => expect(empIdInput.value).toBe('NV081'));
    expect(empIdInput).toHaveAttribute('readonly');

    // Fill required fields and submit
    fireEvent.change(within(dialog).getByLabelText('Họ và tên *'), { target: { value: 'Lê Văn Mới' } });
    fireEvent.change(within(dialog).getByLabelText('Chức danh công việc *'), {
      target: { value: 'Chuyên viên Kinh doanh' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tạo nhân viên' }));

    await waitFor(() => expect(postPayloads.length).toBe(1));
    // Frontend omits employee_id so backend allocates atomically without race collision
    expect(postPayloads[0]).not.toHaveProperty('employee_id');
    expect(postPayloads[0].full_name).toBe('Lê Văn Mới');
    expect(postPayloads[0].position).toBe('Chuyên viên Kinh doanh');
    expect(postPayloads[0].manager_id).toBe('NV001');
  });

  it('2. Separates "Chức danh công việc" (with suggestions & custom entry) from "Nhóm quyền truy cập" with non-mutating role suggestion', async () => {
    renderPage();

    // Table headers use new business labels
    expect(await screen.findByText('Chức danh công việc')).toBeInTheDocument();
    expect(screen.getByText('Nhóm quyền truy cập')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Thêm nhân viên/i }));
    const dialog = await screen.findByRole('dialog');

    // Position input uses datalist suggestions and supports arbitrary new titles
    const posInput = within(dialog).getByLabelText('Chức danh công việc *') as HTMLInputElement;
    expect(posInput.getAttribute('list')).toBe('position-suggestions-list');
    const datalist = dialog.querySelector('#position-suggestions-list');
    expect(datalist).not.toBeNull();
    expect(datalist?.querySelectorAll('option').length).toBeGreaterThanOrEqual(5);

    const roleSelect = within(dialog).getByLabelText(/Nhóm quyền truy cập/i) as HTMLSelectElement;
    // HR dropdown NEVER offers admin or executive
    const roleValues = Array.from(roleSelect.options).map((o) => o.value);
    expect(roleValues).toEqual(['employee', 'manager', 'hr']);
    expect(roleValues).not.toContain('admin');
    expect(roleValues).not.toContain('executive');
    expect(roleSelect.value).toBe('employee');

    // Typing a manager title suggests 'manager' WITHOUT silently overwriting roleSelect
    fireEvent.change(posInput, { target: { value: 'Trưởng phòng Kỹ thuật' } });
    expect(roleSelect.value).toBe('employee');
    const suggestionBanner = within(dialog).getByRole('status');
    expect(suggestionBanner.textContent).toContain('Trưởng phòng');

    // Clicking "Áp dụng gợi ý" applies role = 'manager' and shows scope description
    fireEvent.click(within(dialog).getByRole('button', { name: 'Áp dụng gợi ý' }));
    expect(roleSelect.value).toBe('manager');
    expect(within(dialog).getByText(/Phạm vi quyền \(Trưởng phòng\):/i)).toBeInTheDocument();

    // Typing a privileged title shows restriction notice and never adds admin/executive
    fireEvent.change(posInput, { target: { value: 'Giám đốc Điều hành' } });
    expect(within(dialog).getByRole('note').textContent).toContain('admin/executive');
  });

  it('3. Direct manager dropdown shows formatted labels, recommends by department/role, allows override, and excludes self on edit', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /Thêm nhân viên/i }));
    const dialog = await screen.findByRole('dialog');

    const mgrSelect = within(dialog).getByLabelText('Quản lý trực tiếp') as HTMLSelectElement;
    await waitFor(() => expect(mgrSelect.value).toBe('NV001'));

    // Exact format: "Nguyễn Văn Bình (NV001) — Trưởng phòng Kinh doanh"
    const optionTexts = Array.from(mgrSelect.options).map((o) => o.textContent);
    expect(optionTexts).toContain('Nguyễn Văn Bình (NV001) — Trưởng phòng Kinh doanh');
    expect(optionTexts).toContain('Trần Quốc Hùng (NV003) — Trưởng phòng Kỹ thuật');
    expect(optionTexts).toContain('Trần Minh Quang (NV079) — Giám đốc Điều hành');

    // Switching department to DEPT_TECH auto-suggests NV003
    fireEvent.change(within(dialog).getByLabelText('Phòng ban *'), { target: { value: 'DEPT_TECH' } });
    await waitFor(() => expect(mgrSelect.value).toBe('NV003'));

    // Switching role to manager auto-suggests Executive NV079
    fireEvent.change(within(dialog).getByLabelText(/Nhóm quyền truy cập/i), { target: { value: 'manager' } });
    await waitFor(() => expect(mgrSelect.value).toBe('NV079'));

    // HR can manually override manager freely
    fireEvent.change(mgrSelect, { target: { value: 'NV001' } });
    expect(mgrSelect.value).toBe('NV001');

    // Close Create modal, open Edit modal on NV001 -> NV001 MUST NOT appear in its own manager dropdown,
    // and Nhóm quyền truy cập MUST be read-only (not sent in PATCH)
    fireEvent.click(within(dialog).getByRole('button', { name: 'Hủy' }));
    const editButtons = await screen.findAllByRole('button', { name: /Sửa/i });
    fireEvent.click(editButtons[0]); // NV001 row

    const editDialog = await screen.findByRole('dialog');
    const editMgrSelect = within(editDialog).getByLabelText('Quản lý trực tiếp') as HTMLSelectElement;
    await waitFor(() => expect(editMgrSelect.disabled).toBe(false));
    const editMgrValues = Array.from(editMgrSelect.options).map((o) => o.value);
    expect(editMgrValues).not.toContain('NV001');
    expect(editMgrValues).toContain('NV079');

    // Role select is absent in Edit mode (read-only link to /admin/accounts)
    expect(within(editDialog).queryByLabelText(/Nhóm quyền truy cập \*/i)).not.toBeInTheDocument();
    expect(within(editDialog).getByRole('link', { name: /Quản lý tài khoản/i })).toBeInTheDocument();

    // Saving Edit PATCH omits `role` so Sprint 1 BUG-02 protection is respected
    fireEvent.click(within(editDialog).getByRole('button', { name: 'Lưu thay đổi' }));
    await waitFor(() => expect(patchPayloads.length).toBe(1));
    expect(patchPayloads[0].body).not.toHaveProperty('role');
  });

  it('4. Renders responsive modal layout cleanly with accessible dialog structure', async () => {
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /Thêm nhân viên/i }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    const modalCard = dialog.firstElementChild as HTMLElement;
    expect(modalCard.className).toContain('max-h-[92vh]');
    expect(modalCard.className).toContain('overflow-y-auto');
    expect(modalCard.innerHTML).toContain('grid-cols-1 sm:grid-cols-2');
  });
});
