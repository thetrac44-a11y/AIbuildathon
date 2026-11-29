import { UserRole } from '../types/navigation';

export type AssignableBusinessRole = 'employee' | 'manager' | 'hr';

export interface RoleMetadata {
  code: UserRole;
  label: string;
  shortScope: string;
  description: string;
}

export interface ManagerOption {
  employee_id: string;
  full_name: string;
  position: string;
  department_id: string;
  department_name: string;
  role: UserRole;
}

export interface RoleSuggestionResult {
  suggestedRole: AssignableBusinessRole | null;
  reason: string | null;
  restrictedNotice: string | null;
}

export const ROLE_METADATA: Record<UserRole, RoleMetadata> = {
  employee: {
    code: 'employee',
    label: 'Nhân viên',
    shortScope: 'Phạm vi cá nhân',
    description: 'Chỉ xem chấm công, đơn nghỉ phép, cảnh báo cá nhân và Trợ lý AI trong dữ liệu bản thân.',
  },
  manager: {
    code: 'manager',
    label: 'Trưởng phòng',
    shortScope: 'Phạm vi phòng ban',
    description: 'Quản lý chấm công, duyệt đơn nghỉ phép, xử lý cảnh báo R1–R8 và báo cáo trong phòng ban phụ trách.',
  },
  hr: {
    code: 'hr',
    label: 'Nhân sự (HR)',
    shortScope: 'Nghiệp vụ toàn công ty',
    description: 'Quản trị hồ sơ nhân viên, điều chỉnh công, duyệt phép, nhập Excel và báo cáo toàn công ty (không bao gồm quản trị kỹ thuật Admin).',
  },
  executive: {
    code: 'executive',
    label: 'Cấp lãnh đạo',
    shortScope: 'Điều hành toàn công ty (chỉ đọc)',
    description: 'Xem tổng quan điều hành, phân tích phòng ban, AI chiến lược và phê duyệt đơn cấp cao (chỉ Admin mới được gán).',
  },
  admin: {
    code: 'admin',
    label: 'Quản trị hệ thống',
    shortScope: 'Quản trị kỹ thuật hệ thống',
    description: 'Quản trị tài khoản, ma trận RBAC, kiểm toán, RAG và cấu hình kỹ thuật (chỉ Admin mới được gán).',
  },
};

export const HR_ASSIGNABLE_ROLES: AssignableBusinessRole[] = ['employee', 'manager', 'hr'];

export const POSITION_SUGGESTIONS_BY_DEPT: Record<string, string[]> = {
  DEPT_SALES: [
    'Chuyên viên Kinh doanh',
    'Nhân viên Tư vấn',
    'Chuyên viên Phát triển khách hàng',
    'Trưởng phòng Kinh doanh',
  ],
  DEPT_TECH: [
    'Kỹ sư Phần mềm',
    'Kỹ sư Kiểm thử QA',
    'Kỹ sư Dữ liệu',
    'Trưởng phòng Kỹ thuật',
  ],
  DEPT_HR: [
    'Chuyên viên Nhân sự',
    'Chuyên viên C&B',
    'Chuyên viên Hành chính',
    'Chuyên viên Nhân sự cấp cao',
    'Trưởng phòng Nhân sự',
  ],
  DEPT_MKT: [
    'Chuyên viên Marketing',
    'Chuyên viên Nội dung',
    'Chuyên viên Truyền thông',
    'Trưởng phòng Marketing',
  ],
  DEPT_OPS: [
    'Chuyên viên Vận hành',
    'Điều phối viên',
    'Chuyên viên Hỗ trợ khách hàng',
    'Trưởng phòng Vận hành',
  ],
};

export const ALL_POSITION_SUGGESTIONS: string[] = Array.from(
  new Set(Object.values(POSITION_SUGGESTIONS_BY_DEPT).flat())
);

/**
 * Pure recommendation helper: suggests a business access role from job title text.
 * Never mutates state directly; HR must intentionally apply the suggestion.
 * Never suggests privileged roles (`admin` / `executive`) to HR.
 */
export function suggestRoleFromPosition(position: string): RoleSuggestionResult {
  const normalized = position.trim().toLowerCase();
  if (!normalized) {
    return { suggestedRole: null, reason: null, restrictedNotice: null };
  }

  // Privileged executive/admin titles cannot be granted via HR employee creation
  if (
    /\b(admin|system admin|quản trị hệ thống|quản trị viên hệ thống|giám đốc|tổng giám đốc|ceo|cto|cfo|executive|ban điều hành)\b/i.test(
      normalized
    )
  ) {
    return {
      suggestedRole: null,
      reason: null,
      restrictedNotice:
        'Chức danh cấp Lãnh đạo hoặc Quản trị hệ thống không được cấp nhóm quyền admin/executive từ HR. Hãy tạo hồ sơ cơ bản và để Admin cấp quyền tại Quản lý tài khoản.',
    };
  }

  // HR titles -> suggest 'hr'
  if (
    /(nhân sự|c&b|tuyển dụng|hành chính nhân sự|\bhr\b|human resource)/i.test(normalized)
  ) {
    return {
      suggestedRole: 'hr',
      reason: 'Chức danh thuộc khối Nhân sự (HR)',
      restrictedNotice: null,
    };
  }

  // Department manager / management titles -> suggest 'manager'
  if (
    /(trưởng phòng|phó phòng|quản lý|team lead|head of|\bmanager\b|trưởng nhóm)/i.test(normalized)
  ) {
    return {
      suggestedRole: 'manager',
      reason: 'Chức danh cấp quản lý phòng ban / nhóm',
      restrictedNotice: null,
    };
  }

  // Default regular employee titles
  if (/(chuyên viên|nhân viên|kỹ sư|điều phối|thực tập|cộng tác viên|developer|engineer|analyst)/i.test(normalized)) {
    return {
      suggestedRole: 'employee',
      reason: 'Chức danh nhân sự chuyên môn / vận hành tiêu chuẩn',
      restrictedNotice: null,
    };
  }

  return { suggestedRole: null, reason: null, restrictedNotice: null };
}

/** Format direct manager label strictly as: "Nguyễn Văn Bình (NV001) — Trưởng phòng Kinh doanh" */
export function formatManagerOptionLabel(m: ManagerOption): string {
  return `${m.full_name} (${m.employee_id}) — ${m.position}`;
}

/**
 * Pick the best default direct manager for the given department & target role,
 * always excluding self (`excludeEmployeeId`).
 */
export function findRecommendedManager(
  managers: ManagerOption[],
  departmentId: string,
  targetRole: UserRole,
  excludeEmployeeId?: string | null
): ManagerOption | null {
  const excluded = excludeEmployeeId?.trim().toUpperCase() || null;
  const eligible = managers.filter((m) => m.employee_id.toUpperCase() !== excluded);
  if (eligible.length === 0) return null;

  // If creating/editing a Department Manager, suggest an Executive (Director) first
  if (targetRole === 'manager') {
    const exec = eligible.find((m) => m.role === 'executive');
    if (exec) return exec;
  }

  // Otherwise suggest the active Manager of the selected department
  const deptManager = eligible.find((m) => m.department_id === departmentId && m.role === 'manager');
  if (deptManager) return deptManager;

  // Fallback for HR department (which may have senior HR instead of role='manager')
  const deptHr = eligible.find((m) => m.department_id === departmentId && m.role === 'hr');
  if (deptHr) return deptHr;

  // Final fallback: active Executive
  const fallbackExec = eligible.find((m) => m.role === 'executive');
  return fallbackExec ?? null;
}
