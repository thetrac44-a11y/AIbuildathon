import React from 'react';
import { AlertTriangle, CheckCircle2, Clock, Database, ShieldCheck } from 'lucide-react';
import { KioskScanResponse } from '../types/kiosk';

interface RecognitionOverlayProps {
  visible: boolean;
  outcome: KioskScanResponse | null;
  snapshot: string | null;
  onDismiss: () => void;
}

function getInitials(fullName: string): string {
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return 'NV';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

/**
 * High-contrast Dark Navy confirmation modal shown strictly AFTER Backend confirms Attendance saved.
 * Displays all 7 fields: Avatar/Photo, Full Name, Employee ID, Department, CHECK-IN/OUT, Time, DB Saved status.
 */
export const RecognitionOverlay: React.FC<RecognitionOverlayProps> = ({
  visible,
  outcome,
  snapshot,
  onDismiss,
}) => {
  const isConfirmed =
    visible &&
    outcome &&
    outcome.status === 'recognition_success' &&
    outcome.recognized === true &&
    outcome.result === 'success' &&
    (outcome.action === 'check_in' || outcome.action === 'check_out') &&
    Boolean(outcome.employee);

  if (!isConfirmed || !outcome || !outcome.employee) {
    return null;
  }

  const isCheckIn = outcome.action === 'check_in';
  const timeText = outcome.server_time ? outcome.server_time.slice(11, 19) : '--:--:--';
  const avatarSrc = outcome.employee.avatar_url || snapshot || null;
  const warnings = Array.isArray(outcome.warnings) ? outcome.warnings : [];
  const needsReview = Boolean(outcome.needs_hr_review) || outcome.review_status === 'pending_review';
  const hasWarnings = warnings.length > 0;

  const accent = isCheckIn ? '#34d399' : '#38bdf8';
  const softBg = isCheckIn ? 'rgba(16, 185, 129, 0.16)' : 'rgba(56, 189, 248, 0.16)';
  const borderColor = isCheckIn ? 'rgba(52, 211, 153, 0.55)' : 'rgba(56, 189, 248, 0.55)';

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={isCheckIn ? 'Chấm công vào thành công' : 'Chấm công ra thành công'}
      onClick={onDismiss}
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 50,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'rgba(4, 12, 20, 0.76)',
        backdropFilter: 'blur(6px)',
        padding: 20,
        animation: 'kioskFadeIn 0.2s ease-out',
      }}
    >
      <div
        style={{
          width: '100%',
          maxWidth: 468,
          borderRadius: 20,
          border: `1.5px solid ${borderColor}`,
          background: '#102436',
          overflow: 'hidden',
          boxShadow: '0 28px 70px rgba(0, 0, 0, 0.55)',
          animation: 'kioskFadeSlide 0.24s ease-out',
        }}
      >
        <div
          style={{
            background: softBg,
            borderBottom: `1px solid ${borderColor}`,
            padding: '15px 22px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: 9,
            color: accent,
          }}
        >
          <CheckCircle2 size={24} />
          <span
            style={{
              fontSize: 15,
              fontWeight: 900,
              letterSpacing: '0.07em',
              textTransform: 'uppercase',
            }}
          >
            {isCheckIn ? 'CHẤM CÔNG VÀO THÀNH CÔNG' : 'CHẤM CÔNG RA THÀNH CÔNG'}
          </span>
        </div>

        <div style={{ padding: '22px 26px', textAlign: 'center' }}>
          {avatarSrc ? (
            <img
              src={avatarSrc}
              alt="Ảnh đại diện nhân viên"
              style={{
                width: 92,
                height: 92,
                objectFit: 'cover',
                borderRadius: 18,
                border: `2.5px solid ${accent}`,
                margin: '0 auto 14px',
                display: 'block',
                background: '#07131e',
              }}
            />
          ) : (
            <div
              style={{
                width: 86,
                height: 86,
                borderRadius: 18,
                background: '#07131e',
                color: accent,
                fontSize: 28,
                fontWeight: 800,
                display: 'grid',
                placeItems: 'center',
                margin: '0 auto 14px',
                border: `2.5px solid ${accent}`,
              }}
            >
              {getInitials(outcome.employee.full_name)}
            </div>
          )}

          <h2
            style={{
              margin: '0 0 4px',
              fontSize: 26,
              fontWeight: 800,
              color: '#ffffff',
              letterSpacing: '-0.025em',
            }}
          >
            {outcome.employee.full_name}
          </h2>
          <p style={{ margin: '2px 0', fontSize: 14, color: '#cfe4ef', fontFamily: 'monospace' }}>
            Mã nhân viên: <strong>{outcome.employee.employee_id}</strong>
          </p>
          <p style={{ margin: '2px 0 0', fontSize: 13, color: '#9cb6c7' }}>
            Phòng ban: {outcome.employee.department_name} · {outcome.employee.position}
          </p>

          <div
            style={{
              marginTop: 16,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: 12,
              flexWrap: 'wrap',
            }}
          >
            <div
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 8,
                padding: '9px 16px',
                borderRadius: 12,
                background: '#07131e',
                border: '1px solid rgba(148, 184, 206, 0.25)',
                color: '#ffffff',
              }}
            >
              <Clock size={17} color={accent} />
              <span style={{ fontSize: 12, fontWeight: 700, color: '#9cb6c7' }}>
                {isCheckIn ? 'Giờ vào:' : 'Giờ ra:'}
              </span>
              <span
                style={{
                  fontFamily: 'monospace',
                  fontSize: 22,
                  fontWeight: 800,
                  fontVariantNumeric: 'tabular-nums',
                }}
              >
                {timeText}
              </span>
            </div>

            <span
              className={`ff-badge ${isCheckIn ? '' : 'blue'}`}
              style={{ fontSize: 13, padding: '9px 15px' }}
            >
              {isCheckIn ? 'CHECK-IN' : 'CHECK-OUT'}
            </span>
          </div>

          <div
            style={{
              marginTop: 14,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: 8,
              flexWrap: 'wrap',
            }}
          >
            <span className="kiosk-db-badge">
              <Database size={13} />
              <span>Đã lưu vào HR Database</span>
            </span>
            {needsReview && (
              <span className="kiosk-db-badge warn" data-testid="overlay-pending-review-badge">
                <AlertTriangle size={13} />
                <span>Chờ HR/Manager xem xét</span>
              </span>
            )}
            {outcome.liveness?.status === 'live' && (
              <span
                className="kiosk-db-badge"
                style={{ borderColor: 'rgba(56, 189, 248, 0.4)', color: '#bae6fd' }}
              >
                <ShieldCheck size={13} />
                <span>Xác minh người thật: Đạt</span>
              </span>
            )}
          </div>

          {hasWarnings && (
            <div
              data-testid="overlay-attendance-warnings"
              style={{
                marginTop: 14,
                textAlign: 'left',
                borderRadius: 12,
                padding: '11px 13px',
                background: 'rgba(245, 158, 11, 0.14)',
                border: '1px solid rgba(251, 191, 36, 0.48)',
                color: '#fef3c7',
                maxHeight: 165,
                overflowY: 'auto',
              }}
            >
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  fontSize: 12,
                  fontWeight: 800,
                  color: '#fde68a',
                  marginBottom: 6,
                }}
              >
                <AlertTriangle size={14} style={{ flex: 'none' }} />
                <span>Cảnh báo bất thường · Bản ghi vẫn đã được lưu</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {warnings.map((w, idx) => (
                  <div
                    key={`${w.rule_code}-${w.anomaly_id ?? idx}`}
                    style={{
                      fontSize: 12,
                      lineHeight: 1.45,
                      color: '#fef3c7',
                      display: 'flex',
                      alignItems: 'flex-start',
                      gap: 7,
                    }}
                  >
                    <span
                      style={{
                        flex: 'none',
                        padding: '1px 6px',
                        borderRadius: 5,
                        background: 'rgba(251, 191, 36, 0.24)',
                        border: '1px solid rgba(251, 191, 36, 0.5)',
                        color: '#fde68a',
                        fontSize: 10.5,
                        fontWeight: 800,
                        fontFamily: 'monospace',
                      }}
                    >
                      {w.rule_code}
                    </span>
                    <span>{w.message}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="kiosk-progress-bar" style={{ marginTop: 16 }} aria-hidden="true">
            <div style={{ background: accent }} />
          </div>

          <p style={{ marginTop: 10, marginBottom: 0, fontSize: 12, color: '#7b99ab' }}>
            Tự động quay về màn hình chờ sau {hasWarnings ? '6' : '4'} giây · Chạm để đóng ngay
          </p>
        </div>
      </div>
    </div>
  );
};
