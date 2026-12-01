import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Save, ShieldAlert } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { apiFetch, ApiError } from '../lib/api';
import { StatusBadge } from '../components/ui/StatusBadge';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { ErrorState } from '../components/ui/ErrorState';
import { Alert, Card, PageHeader } from '../components/ui/Card';
import { Button } from '../components/ui/Button';
import { Toggle } from '../components/ui/FormControls';

interface SettingItem {
  setting_key: string;
  category: string;
  setting_value: string;
  value_type: string;
  description: string | null;
  updated_at: string;
}

const CATEGORY_LABELS: Record<string, string> = {
  ai: 'Trí tuệ nhân tạo & RAG',
  embedding: 'Embedding & Vector tìm kiếm',
  evidence: 'Bằng chứng chấm công & Lưu trữ',
  kiosk: 'Face Kiosk & Nhận diện',
  workflow: 'Quy trình phê duyệt',
  audit: 'Kiểm toán & Lưu trữ',
  security: 'Bảo mật & Xác thực',
  general: 'Cài đặt hệ thống chung',
};

export const SystemConfigPage: React.FC = () => {
  const { showToast } = useAuth();
  const [items, setItems] = useState<SettingItem[]>([]);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [dbEngine, setDbEngine] = useState<string>('sqlite');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadConfig = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<{ items: SettingItem[]; database_engine: string }>('/system/config');
      setItems(res.items || []);
      setDbEngine(res.database_engine || 'sqlite');
      const map: Record<string, string> = {};
      for (const s of res.items || []) map[s.setting_key] = s.setting_value;
      setDraft(map);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không thể tải cấu hình hệ thống.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadConfig();
  }, [loadConfig]);

  const changedCount = useMemo(
    () => items.filter((s) => draft[s.setting_key] !== s.setting_value).length,
    [items, draft]
  );

  const groupedItems = useMemo(() => {
    const groups: Record<string, SettingItem[]> = {};
    for (const s of items) {
      const cat = s.category || 'general';
      if (!groups[cat]) groups[cat] = [];
      groups[cat].push(s);
    }
    return Object.entries(groups);
  }, [items]);

  const handleSave = async () => {
    const changed = items
      .filter((s) => draft[s.setting_key] !== s.setting_value)
      .map((s) => ({ setting_key: s.setting_key, setting_value: draft[s.setting_key] ?? '' }));
    if (changed.length === 0) {
      showToast('Không có thay đổi nào cần lưu.', 'info');
      return;
    }
    setSaving(true);
    try {
      await apiFetch('/system/config', {
        method: 'PATCH',
        body: JSON.stringify({ settings: changed }),
      });
      showToast(`Đã cập nhật ${changed.length} thiết lập hệ thống.`, 'success');
      loadConfig();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Lưu cấu hình thất bại.', 'error');
    } finally {
      setSaving(false);
    }
  };

  if (loading && items.length === 0) return <LoadingSkeleton rows={5} />;
  if (error) return <ErrorState message={error} onRetry={loadConfig} />;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Cấu hình Kỹ thuật Hệ thống"
        subtitle="Quản trị tham số AI Provider, Embedding, Face Kiosk, Workflow phê duyệt cấp cao và chính sách lưu giữ Audit."
        badge={<StatusBadge label={dbEngine} variant="info" showDot={false} />}
        actions={
          <Button
            variant="primary"
            size="md"
            isLoading={saving}
            onClick={handleSave}
            leftIcon={<Save className="w-4 h-4" />}
          >
            {saving ? 'Đang lưu...' : changedCount > 0 ? `Lưu cấu hình (${changedCount})` : 'Lưu cấu hình'}
          </Button>
        }
      />

      <Alert variant="info" title="Nguyên tắc bảo mật tham số hệ thống">
        <span className="inline-flex items-center gap-1.5">
          <ShieldAlert className="w-3.5 h-3.5 shrink-0 hidden" />
          Bảng cấu hình này chỉ quản lý tham số kỹ thuật không nhạy cảm. API Key, JWT Secret và mật
          khẩu cơ sở dữ liệu luôn được tách riêng trong biến môi trường máy chủ.
        </span>
      </Alert>

      <div className="space-y-4">
        {groupedItems.map(([category, groupSettings]) => (
          <Card key={category} padding="none" className="overflow-hidden">
            <div className="px-5 py-3 bg-slate-50/90 border-b border-brand-border flex items-center justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-600">
                {CATEGORY_LABELS[category] || category}
              </h3>
              <span className="text-[11px] text-slate-400">{groupSettings.length} tham số</span>
            </div>
            <div className="divide-y divide-slate-100">
              {groupSettings.map((s) => {
                const rawVal = draft[s.setting_key] ?? '';
                const isBool =
                  s.value_type === 'boolean' ||
                  s.value_type === 'bool' ||
                  rawVal === 'true' ||
                  rawVal === 'false';
                const isModified = rawVal !== s.setting_value;
                return (
                  <div
                    key={s.setting_key}
                    className={`px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 transition-colors ${
                      isModified ? 'bg-blue-50/35' : ''
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-mono font-semibold text-slate-900">
                          {s.setting_key}
                        </span>
                        {isModified && <StatusBadge label="Đã sửa" variant="pending" showDot={false} />}
                      </div>
                      {s.description && (
                        <p className="text-xs text-slate-500 mt-0.5 leading-relaxed">{s.description}</p>
                      )}
                    </div>
                    <div className="shrink-0">
                      {isBool ? (
                        <Toggle
                          checked={rawVal.toLowerCase() === 'true' || rawVal === '1'}
                          onChange={(checked) =>
                            setDraft({ ...draft, [s.setting_key]: checked ? 'true' : 'false' })
                          }
                          label={rawVal.toLowerCase() === 'true' || rawVal === '1' ? 'Đang bật' : 'Đang tắt'}
                        />
                      ) : (
                        <input
                          type="text"
                          aria-label={s.setting_key}
                          value={rawVal}
                          onChange={(e) => setDraft({ ...draft, [s.setting_key]: e.target.value })}
                          className="w-full sm:w-64 h-9 px-3 text-xs rounded-control border border-brand-border bg-white font-mono text-slate-900 hover:border-slate-300 focus:outline-none focus:border-brand-blue focus:ring-2 focus:ring-brand-blue/15"
                        />
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
};
