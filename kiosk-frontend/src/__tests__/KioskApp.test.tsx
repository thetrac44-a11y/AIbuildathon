import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { App } from '../App';
import { formatKioskClockVietnam } from '../components/KioskHeader';

const MOCK_STATUS = {
  activated: true,
  device: {
    kiosk_device_id: 'KIOSK-HQ-01',
    device_name: 'Cổng chính Tầng 1',
    location_name: 'Sảnh lễ tân HQ',
    branch_name: 'Trụ sở chính Hà Nội',
    device_status: 'active',
    is_active: true,
    session_id: 'KS-SECRET-NEVER-SHOW',
    activated_at: '2026-12-01 07:00:00',
    last_seen_at: '2026-12-01 08:00:00',
  },
  engine: {
    ready: true,
    initialized: true,
    provider: 'insightface',
    onnx_provider: 'CPUExecutionProvider',
    model_name: 'buffalo_l',
    model_version: 'v1',
    model_checksum: 'abc123',
    embedding_dimension: 512,
    liveness_implemented: false,
    liveness_note: 'Chưa triển khai Liveness Detection.',
    error: null,
  },
  kiosk_config: {
    scan_interval_ms: 60000,
    employee_cooldown_seconds: 60,
    auto_punch_enabled: true,
    checkin_window_start: '06:00',
    checkin_window_end: '13:00',
    checkout_earliest_time: '12:00',
    similarity_threshold: 0.45,
    second_best_margin: 0.06,
    liveness_required: false,
  },
};

const MOCK_PREVIEW_OK = {
  face_count: 1,
  ready_to_capture: true,
  guidance: 'Khuôn mặt đạt chất lượng.',
  faces: [
    {
      bbox: [120, 80, 320, 320],
      det_score: 0.92,
      quality_ok: true,
      quality_message: 'Khuôn mặt đạt chất lượng.',
      brightness: 130.5,
      face_width: 200,
      face_height: 240,
    },
  ],
  width: 640,
  height: 480,
};

const MOCK_RECENT = {
  today: '2026-12-01',
  timezone: 'Asia/Ho_Chi_Minh',
  kiosk_device_id: 'KIOSK-HQ-01',
  device_name: 'Cổng chính Tầng 1',
  check_ins: 3,
  check_outs: 1,
  failed_scans: 2,
  recent: [
    {
      id: 101,
      employee_id: 'NV007',
      full_name: 'Nguyễn Văn An',
      department_name: 'Kinh doanh',
      action: 'check_in',
      result: 'success',
      similarity_score: 0.7921,
      message: 'Chấm công vào thành công',
      created_at: '2026-12-01 08:15:32',
      work_date: '2026-12-01',
      check_in: '2026-12-01 08:15:32',
      check_out: null,
      source: 'face_kiosk',
    },
  ],
};

describe('FaceFlow Enterprise Attendance Kiosk — Professional UI, Unified Status & Core Flows', () => {
  const fetchMock = vi.fn();
  const stopTrackMock = vi.fn();
  const getUserMediaMock = vi.fn();
  const strokeRectMock = vi.fn();
  const fillTextMock = vi.fn();

  beforeEach(() => {
    window.history.replaceState(null, '', '/');
    localStorage.clear();
    sessionStorage.clear();
    fetchMock.mockReset();
    stopTrackMock.mockReset();
    getUserMediaMock.mockReset();
    strokeRectMock.mockReset();
    fillTextMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);

    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      drawImage: vi.fn(),
      clearRect: vi.fn(),
      strokeRect: strokeRectMock,
      fillText: fillTextMock,
      beginPath: vi.fn(),
      moveTo: vi.fn(),
      lineTo: vi.fn(),
      stroke: vi.fn(),
      lineWidth: 2,
      font: '',
      strokeStyle: '',
      fillStyle: '',
    } as unknown as CanvasRenderingContext2D);
    vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockReturnValue(
      'data:image/jpeg;base64,' + 'A'.repeat(64)
    );
    vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);

    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: getUserMediaMock,
        enumerateDevices: vi.fn().mockResolvedValue([
          { kind: 'videoinput', deviceId: 'cam-1', label: 'Webcam HD' },
        ]),
      },
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('formats real-time clock strictly in Asia/Ho_Chi_Minh timezone and updates every second', async () => {
    // 2026-12-01 08:15:59+07:00 == 2026-12-01 01:15:59Z
    const formatted = formatKioskClockVietnam(new Date('2026-12-01T01:15:59Z'));
    expect(formatted.timeStr).toBe('08:15:59');
    expect(formatted.dateStr).toContain('01/12/2026');

    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] });
    vi.setSystemTime(new Date('2026-12-01T08:15:59+07:00'));

    getUserMediaMock.mockResolvedValue({
      getTracks: () => [{ stop: stopTrackMock, onended: null }],
      getVideoTracks: () => [
        { stop: stopTrackMock, onended: null, getSettings: () => ({ deviceId: 'cam-1' }) },
      ],
    });
    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/kiosk/status')) return { ok: true, status: 200, json: async () => MOCK_STATUS };
      return { ok: true, status: 200, json: async () => MOCK_RECENT };
    });

    render(<App />);
    expect(await screen.findByTestId('kiosk-clock-time')).toHaveTextContent('08:15:59');
    expect(screen.getByTestId('kiosk-clock-date').textContent).toContain('01/12/2026');

    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(screen.getByTestId('kiosk-clock-time')).toHaveTextContent('08:16:00');
  });

  it('shows unregistered HR/Admin notice on `/` with ZERO Pairing Code form when device is unactivated', async () => {
    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/kiosk/status') || url.includes('/kiosk/session/refresh')) {
        return {
          ok: false,
          status: 401,
          json: async () => ({ detail: 'Thiết bị chưa được kích hoạt.' }),
        };
      }
      return { ok: true, status: 200, json: async () => ({ status: 'ok' }) };
    });

    render(<App />);

    expect(await screen.findByText('Thiết bị chưa được đăng ký kích hoạt')).toBeInTheDocument();
    expect(document.querySelectorAll('input')).toHaveLength(0);
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it('renders READY state, compact 4 device info cards, clean camera controls, and survives refresh', async () => {
    getUserMediaMock.mockResolvedValue({
      getTracks: () => [{ stop: stopTrackMock, onended: null }],
      getVideoTracks: () => [
        { stop: stopTrackMock, onended: null, getSettings: () => ({ deviceId: 'cam-1' }) },
      ],
    });

    let statusCalls = 0;
    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/kiosk/status')) {
        statusCalls += 1;
        if (statusCalls === 1) {
          return { ok: false, status: 401, json: async () => ({ detail: 'Access cookie expired' }) };
        }
        return { ok: true, status: 200, json: async () => MOCK_STATUS };
      }
      if (url.includes('/kiosk/session/refresh')) {
        return { ok: true, status: 200, json: async () => ({ status: 'refreshed' }) };
      }
      if (url.includes('/kiosk/preview')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            face_count: 0,
            ready_to_capture: false,
            guidance: 'Không thấy khuôn mặt.',
            faces: [],
            width: 640,
            height: 480,
          }),
        };
      }
      return { ok: true, status: 200, json: async () => MOCK_RECENT };
    });

    const firstRender = render(<App />);

    // Enterprise Header + Camera Live + READY state
    expect(await screen.findByText('CAMERA LIVE')).toBeInTheDocument();
    expect(screen.getByText('FaceFlow')).toBeInTheDocument();
    expect(screen.getByText('HR Attendance Copilot')).toBeInTheDocument();
    expect(screen.getByText('Backend: Trực tuyến')).toBeInTheDocument();
    expect(screen.getByText('Kiosk: Hoạt động')).toBeInTheDocument();
    expect(screen.getByTestId('kiosk-status-ready')).toBeInTheDocument();
    expect(screen.getByText('Sẵn sàng chấm công')).toBeInTheDocument();
    expect(screen.getByText('Vui lòng nhìn vào camera để chấm công.')).toBeInTheDocument();

    // 4 compact device info cards (Section 6)
    expect(screen.getByText('Tự động')).toBeInTheDocument();
    expect(screen.getByText('06:00–13:00')).toBeInTheDocument();
    expect(screen.getByText('12:00')).toBeInTheDocument();
    expect(screen.getByText('InsightFace buffalo_l')).toBeInTheDocument();

    // Auto Scan strip clean without manual scan button clutter
    expect(screen.queryByRole('button', { name: /Nhận diện & Chấm công/i })).not.toBeInTheDocument();
    expect(screen.getByText('Chế độ quét tự động đang bật')).toBeInTheDocument();

    // Slim Footer (zero secrets)
    expect(screen.getByText('KIOSK-HQ-01')).toBeInTheDocument();
    expect(screen.getByText('Trụ sở chính Hà Nội')).toBeInTheDocument();
    expect(screen.queryByText('KS-SECRET-NEVER-SHOW')).not.toBeInTheDocument();

    firstRender.unmount();
    expect(stopTrackMock).toHaveBeenCalled();

    const secondRender = render(<App />);
    expect(await screen.findByText('CAMERA LIVE')).toBeInTheDocument();
    secondRender.unmount();
  });

  it('auto-provisions via hidden `/admin-setup#device_id=...&code=...`, scrubs URL hash, and redirects to `/`', async () => {
    window.history.replaceState(null, '', '/admin-setup#device_id=KIOSK-HQ-01&code=ABCD-1234-EFGH');
    getUserMediaMock.mockResolvedValue({
      getTracks: () => [{ stop: stopTrackMock, onended: null }],
      getVideoTracks: () => [
        { stop: stopTrackMock, onended: null, getSettings: () => ({ deviceId: 'cam-1' }) },
      ],
    });

    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/kiosk/activate')) {
        return { ok: true, status: 200, json: async () => ({ status: 'activated', ...MOCK_STATUS }) };
      }
      if (url.includes('/kiosk/preview')) {
        return { ok: true, status: 200, json: async () => MOCK_PREVIEW_OK };
      }
      return { ok: true, status: 200, json: async () => MOCK_RECENT };
    });

    render(<App />);
    expect(await screen.findByText('CAMERA LIVE')).toBeInTheDocument();
    expect(window.location.pathname).toBe('/');
    expect(window.location.hash).toBe('');
  });

  it('handles FAILURE states cleanly (camera denied, revoked device, backend disconnected) with zero fake punches', async () => {
    const err = new Error('Permission denied');
    (err as Error & { name: string }).name = 'NotAllowedError';
    getUserMediaMock.mockRejectedValueOnce(err);
    fetchMock.mockResolvedValueOnce({ ok: true, status: 200, json: async () => MOCK_STATUS });

    const rCam = render(<App />);
    expect(await screen.findByText('Cần cấp quyền truy cập Camera')).toBeInTheDocument();
    expect(screen.getByText('Camera chưa sẵn sàng')).toBeInTheDocument();
    rCam.unmount();

    fetchMock.mockImplementation(async () => ({
      ok: false,
      status: 403,
      json: async () => ({ detail: 'Thiết bị Kiosk đã bị vô hiệu hóa.' }),
    }));
    const rRevoked = render(<App />);
    expect(await screen.findByText('Thiết bị đã bị vô hiệu hóa hoặc thu hồi')).toBeInTheDocument();
    rRevoked.unmount();

    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
    const rOffline = render(<App />);
    expect(await screen.findByText('Mất kết nối máy chủ HR Backend')).toBeInTheDocument();
    rOffline.unmount();
  });

  it('uses ONE unified status area across READY -> PROCESSING (zero 4-step technical messages, zero popup modal) -> SUCCESS (CHECK-IN & CHECK-OUT) -> DUPLICATE -> FAILURE & Drawers', async () => {
    getUserMediaMock.mockResolvedValue({
      getTracks: () => [{ stop: stopTrackMock, onended: null }],
      getVideoTracks: () => [
        { stop: stopTrackMock, onended: null, getSettings: () => ({ deviceId: 'cam-1' }) },
      ],
    });

    let resolveScan!: (val: unknown) => void;
    const pendingScan = new Promise((res) => {
      resolveScan = res;
    });
    let scanCount = 0;

    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/kiosk/status')) {
        return { ok: true, status: 200, json: async () => MOCK_STATUS };
      }
      if (url.includes('/kiosk/preview')) {
        return { ok: true, status: 200, json: async () => MOCK_PREVIEW_OK };
      }
      if (url.includes('/kiosk/recent')) {
        return { ok: true, status: 200, json: async () => MOCK_RECENT };
      }
      if (url.includes('/kiosk/scan')) {
        scanCount += 1;
        if (scanCount === 1) return pendingScan;
        if (scanCount === 2) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              status: 'recognition_success',
              recognized: true,
              action: 'check_out',
              result: 'success',
              failure_code: null,
              message: 'Chấm công ra (CHECK-OUT) thành công lúc 17:32:10.',
              employee: {
                employee_id: 'NV007',
                full_name: 'Nguyễn Văn An',
                department_id: 'DEPT_SALES',
                department_name: 'Kinh doanh',
                position: 'Nhân viên Kinh doanh',
              },
              attendance: {
                id: 1,
                work_date: '2026-12-01',
                check_in: '2026-12-01 08:15:32',
                check_out: '2026-12-01 17:32:10',
                status: 'present',
                source: 'face_kiosk',
              },
              similarity_score: 0.81,
              liveness: { implemented: false, status: 'not_checked', note: 'Chưa bật Liveness' },
              cooldown_seconds: 60,
              server_time: '2026-12-01 17:32:10',
            }),
          };
        }
        if (scanCount === 3) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              status: 'attendance_already_completed',
              recognized: true,
              action: 'none',
              result: 'duplicate',
              failure_code: 'duplicate_checkin',
              message: 'Bạn đã chấm công vào trước đó lúc 08:15:32.',
              employee: {
                employee_id: 'NV007',
                full_name: 'Nguyễn Văn An',
                department_id: 'DEPT_SALES',
                department_name: 'Kinh doanh',
                position: 'Nhân viên Kinh doanh',
              },
              attendance: {
                id: 1,
                work_date: '2026-12-01',
                check_in: '2026-12-01 08:15:32',
                check_out: null,
                status: 'present',
                source: 'face_kiosk',
              },
              similarity_score: 0.78,
              liveness: { implemented: false, status: 'not_checked', note: 'Chưa bật Liveness' },
              cooldown_seconds: 60,
              server_time: '2026-12-01 08:20:00',
            }),
          };
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            status: 'recognition_failed',
            recognized: false,
            action: 'none',
            result: 'unrecognized',
            failure_code: 'unrecognized',
            message: 'Không nhận diện được khuôn mặt.',
            employee: null,
            attendance: null,
            similarity_score: 0.21,
            liveness: { implemented: false, status: 'not_checked', note: 'Chưa bật Liveness' },
            cooldown_seconds: 0,
            server_time: '2026-12-01 17:33:00',
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({ status: 'ok' }) };
    });

    render(<App />);
    expect(await screen.findByText('CAMERA LIVE')).toBeInTheDocument();

    // Face Detection bounding box drawn cleanly while status remains calm READY
    await waitFor(
      () => {
        expect(strokeRectMock).toHaveBeenCalled();
        expect(fillTextMock).toHaveBeenCalledWith(
          'Mặt đạt chất lượng',
          expect.any(Number),
          expect.any(Number)
        );
        expect(screen.getByText('Phát hiện: 1 khuôn mặt')).toBeInTheDocument();
      },
      { timeout: 2500 }
    );

    // Switch to manual mode -> manual button appears
    fireEvent.click(screen.getByRole('button', { name: 'Thủ công' }));
    const scanBtn = screen.getByRole('button', { name: /Nhận diện & Chấm công/i });

    // B. PROCESSING: single calm state, single-flight mutex, NO 4-step technical messages!
    fireEvent.click(scanBtn);
    fireEvent.click(scanBtn);
    expect(await screen.findByTestId('kiosk-status-processing')).toBeInTheDocument();
    expect(screen.getByText('Vui lòng giữ khuôn mặt trong khung hình.')).toBeInTheDocument();
    expect(screen.queryByText(/Đang thu thập dữ liệu camera/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Đang xác minh người thật/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Đang xử lý chấm công/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/HR Database/i)).not.toBeInTheDocument();
    expect(screen.queryByText('Nguyễn Văn An')).not.toBeInTheDocument();
    expect(scanCount).toBe(1);

    // C1. SUCCESS CHECK-IN — rendered directly in single status panel (NO duplicate popup dialog!)
    resolveScan({
      ok: true,
      status: 200,
      json: async () => ({
        status: 'recognition_success',
        recognized: true,
        action: 'check_in',
        result: 'success',
        failure_code: null,
        message: 'Chấm công vào (CHECK-IN) thành công lúc 08:15:32.',
        employee: {
          employee_id: 'NV007',
          full_name: 'Nguyễn Văn An',
          department_id: 'DEPT_SALES',
          department_name: 'Kinh doanh',
          position: 'Nhân viên Kinh doanh',
        },
        attendance: {
          id: 1,
          work_date: '2026-12-01',
          check_in: '2026-12-01 08:15:32',
          check_out: null,
          status: 'present',
          source: 'face_kiosk',
        },
        similarity_score: 0.79,
        liveness: { implemented: false, status: 'not_checked', note: 'Chưa bật Liveness' },
        cooldown_seconds: 60,
        server_time: '2026-12-01 08:15:32',
      }),
    });

    expect(await screen.findByTestId('kiosk-status-success')).toBeInTheDocument();
    expect(screen.getByText('CHẤM CÔNG THÀNH CÔNG')).toBeInTheDocument();
    expect(screen.getByText('Nguyễn Văn An')).toBeInTheDocument();
    expect(screen.getByText(/NV007/)).toBeInTheDocument();
    expect(screen.getByText('Check-in (Vào ca)')).toBeInTheDocument();
    expect(screen.getByText('08:15:32')).toBeInTheDocument();
    expect(screen.getByText('01/12/2026')).toBeInTheDocument();
    expect(screen.getByText('Đã ghi nhận')).toBeInTheDocument();
    // Strictly ZERO separate popup modal!
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // C2. SUCCESS CHECK-OUT
    fireEvent.click(screen.getByRole('button', { name: 'Sẵn sàng lượt tiếp theo' }));
    fireEvent.click(screen.getByRole('button', { name: /Nhận diện & Chấm công/i }));
    expect(await screen.findByText('Check-out (Ra ca)')).toBeInTheDocument();
    expect(screen.getByText('CHẤM CÔNG THÀNH CÔNG')).toBeInTheDocument();
    expect(screen.getByText('17:32:10')).toBeInTheDocument();
    expect(screen.getByText('01/12/2026')).toBeInTheDocument();

    // DUPLICATE
    fireEvent.click(screen.getByRole('button', { name: 'Sẵn sàng lượt tiếp theo' }));
    fireEvent.click(screen.getByRole('button', { name: /Nhận diện & Chấm công/i }));
    expect(await screen.findByTestId('kiosk-status-duplicate')).toBeInTheDocument();
    expect(screen.getByText('ĐÃ CHẤM CÔNG TRƯỚC ĐÓ')).toBeInTheDocument();

    // E. FAILURE (unrecognized — never shows any employee info)
    fireEvent.click(screen.getByRole('button', { name: /Nhận diện & Chấm công/i }));
    expect(await screen.findByTestId('kiosk-status-failure')).toBeInTheDocument();
    expect(screen.getByText('Không nhận diện được khuôn mặt')).toBeInTheDocument();
    expect(screen.queryByText('Nguyễn Văn An')).not.toBeInTheDocument();

    // Drawers (Today & Settings) preserved cleanly
    fireEvent.click(screen.getByRole('button', { name: 'Chấm công hôm nay' }));
    expect(await screen.findByText('0.7921')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Đóng bảng phụ' }));

    fireEvent.click(screen.getByRole('button', { name: 'Cài đặt thiết bị' }));
    expect(await screen.findByText('buffalo_l')).toBeInTheDocument();
  });

  it('captures a 4-frame burst in RAM for Liveness Detection under ONE calm PROCESSING state and handles LIVENESS_FAILED, LIVENESS_ERROR, and LIVE SUCCESS cleanly', async () => {
    getUserMediaMock.mockResolvedValue({
      getTracks: () => [{ stop: stopTrackMock, onended: null }],
      getVideoTracks: () => [
        { stop: stopTrackMock, onended: null, getSettings: () => ({ deviceId: 'cam-1' }) },
      ],
    });

    let frameIdx = 0;
    vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockImplementation(() => {
      frameIdx += 1;
      return `data:image/jpeg;base64,${String(frameIdx).padStart(4, '0')}${'B'.repeat(60)}`;
    });

    const LIVE_STATUS = {
      ...MOCK_STATUS,
      engine: {
        ...MOCK_STATUS.engine,
        landmarks_ready: true,
        liveness_implemented: true,
        pad_model_loaded: false,
        liveness_note: 'Đã kích hoạt Liveness Detection đa khung hình (2d106det).',
      },
      kiosk_config: {
        ...MOCK_STATUS.kiosk_config,
        auto_punch_enabled: false,
        liveness_required: true,
        liveness_min_frames: 3,
        liveness_max_frames: 6,
      },
    };

    const capturedPayloads: Array<{ image: string; liveness_frames?: string[] }> = [];
    let scanCall = 0;

    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/kiosk/status')) return { ok: true, status: 200, json: async () => LIVE_STATUS };
      if (url.includes('/kiosk/preview')) return { ok: true, status: 200, json: async () => MOCK_PREVIEW_OK };
      if (url.includes('/kiosk/recent')) return { ok: true, status: 200, json: async () => MOCK_RECENT };
      if (url.includes('/kiosk/scan')) {
        scanCall += 1;
        if (init?.body && typeof init.body === 'string') {
          capturedPayloads.push(JSON.parse(init.body));
        }
        if (scanCall === 1) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              status: 'liveness_failed',
              recognized: false,
              action: 'none',
              result: 'liveness_failed',
              failure_code: 'static_image_detected',
              message: 'Phát hiện ảnh tĩnh không có biến đổi sinh học tự nhiên trước camera.',
              employee: null,
              attendance: null,
              similarity_score: null,
              liveness: { implemented: true, status: 'spoof', score: 0.05, failure_code: 'static_image_detected' },
              cooldown_seconds: 0,
              server_time: '2026-12-01 08:25:00',
            }),
          };
        }
        if (scanCall === 2) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              status: 'liveness_error',
              recognized: false,
              action: 'none',
              result: 'error',
              failure_code: 'liveness_service_error',
              message: 'Không thể thực hiện xác minh. Vui lòng liên hệ quản trị viên.',
              employee: null,
              attendance: null,
              similarity_score: null,
              liveness: { implemented: true, status: 'error', score: null, failure_code: 'liveness_service_error' },
              cooldown_seconds: 0,
              server_time: '2026-12-01 08:25:10',
            }),
          };
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            status: 'recognition_success',
            recognized: true,
            action: 'check_in',
            result: 'success',
            failure_code: null,
            message: 'Chấm công vào (CHECK-IN) thành công lúc 08:25:20.',
            employee: {
              employee_id: 'NV081',
              full_name: 'Trac The',
              department_id: 'DEPT_SALES',
              department_name: 'Kinh doanh',
              position: 'Nhân viên Kinh doanh',
            },
            attendance: {
              id: 81,
              work_date: '2026-12-01',
              check_in: '2026-12-01 08:25:20',
              check_out: null,
              status: 'present',
              source: 'face_kiosk',
            },
            similarity_score: 0.87,
            liveness: { implemented: true, status: 'live', score: 0.86, failure_code: null },
            cooldown_seconds: 60,
            server_time: '2026-12-01 08:25:20',
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({ status: 'ok' }) };
    });

    render(<App />);
    expect(await screen.findByText('CAMERA LIVE')).toBeInTheDocument();

    // 1. Trigger scan -> single calm PROCESSING state, captures 4 distinct frames, handles LIVENESS_FAILED
    const scanBtn = screen.getByRole('button', { name: /Nhận diện & Chấm công/i });
    fireEvent.click(scanBtn);
    expect(await screen.findByTestId('kiosk-status-processing')).toBeInTheDocument();

    expect(await screen.findByText('Xác minh khuôn mặt chưa đạt', {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.queryByText('Trac The')).not.toBeInTheDocument();
    expect(capturedPayloads).toHaveLength(1);
    expect(capturedPayloads[0].liveness_frames).toHaveLength(4);
    expect(new Set(capturedPayloads[0].liveness_frames).size).toBe(4);

    // 2. Second scan -> backend LIVENESS_ERROR handled cleanly
    fireEvent.click(screen.getByRole('button', { name: /Nhận diện & Chấm công/i }));
    expect(
      await screen.findByText('Không thể thực hiện xác minh. Vui lòng liên hệ quản trị viên.', {}, { timeout: 4000 })
    ).toBeInTheDocument();

    // 3. Third scan -> Liveness LIVE + NV081 confirmed Check-in
    fireEvent.click(screen.getByRole('button', { name: /Nhận diện & Chấm công/i }));
    expect(await screen.findByText('CHẤM CÔNG THÀNH CÔNG', {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByText('Trac The')).toBeInTheDocument();
    expect(screen.getByText('08:25:20')).toBeInTheDocument();
  }, 15000);

  it('auto-triggers multi-frame Liveness scan without starvation and recovers from HTTP 500 / network disconnect without reload', async () => {
    getUserMediaMock.mockResolvedValue({
      getTracks: () => [{ stop: stopTrackMock, onended: null }],
      getVideoTracks: () => [
        { stop: stopTrackMock, onended: null, getSettings: () => ({ deviceId: 'cam-1' }) },
      ],
    });

    let frameIdx = 0;
    vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockImplementation(() => {
      frameIdx += 1;
      return `data:image/jpeg;base64,${String(frameIdx).padStart(4, '0')}${'C'.repeat(60)}`;
    });

    const AUTO_LIVE_STATUS = {
      ...MOCK_STATUS,
      engine: { ...MOCK_STATUS.engine, landmarks_ready: true, liveness_implemented: true, pad_model_loaded: false },
      kiosk_config: {
        ...MOCK_STATUS.kiosk_config,
        scan_interval_ms: 1800,
        auto_punch_enabled: true,
        liveness_required: true,
        liveness_min_frames: 3,
        liveness_max_frames: 6,
      },
    };

    let scanAttempt = 0;
    const scanBodies: Array<{ image: string; liveness_frames?: string[] }> = [];

    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/kiosk/status')) return { ok: true, status: 200, json: async () => AUTO_LIVE_STATUS };
      if (url.includes('/kiosk/preview')) return { ok: true, status: 200, json: async () => MOCK_PREVIEW_OK };
      if (url.includes('/kiosk/recent')) return { ok: true, status: 200, json: async () => MOCK_RECENT };
      if (url.includes('/kiosk/scan')) {
        scanAttempt += 1;
        if (init?.body && typeof init.body === 'string') {
          scanBodies.push(JSON.parse(init.body));
        }
        if (scanAttempt === 1) {
          return { ok: false, status: 500, json: async () => ({ detail: 'Internal Server Error' }) };
        }
        if (scanAttempt === 2) {
          throw new TypeError('Failed to fetch');
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            status: 'recognition_success',
            recognized: true,
            action: 'check_in',
            result: 'success',
            failure_code: null,
            message: 'Chấm công vào (CHECK-IN) thành công lúc 08:30:00.',
            employee: {
              employee_id: 'NV081',
              full_name: 'Trac The',
              department_id: 'DEPT_SALES',
              department_name: 'Kinh doanh',
              position: 'Nhân viên Kinh doanh',
            },
            attendance: {
              id: 82,
              work_date: '2026-12-01',
              check_in: '2026-12-01 08:30:00',
              check_out: null,
              status: 'present',
              source: 'face_kiosk',
            },
            similarity_score: 0.88,
            liveness: { implemented: true, status: 'live', score: 0.84, failure_code: null },
            cooldown_seconds: 60,
            server_time: '2026-12-01 08:30:00',
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({ status: 'ok' }) };
    });

    render(<App />);
    expect(await screen.findByText('CAMERA LIVE')).toBeInTheDocument();

    // 1. Auto-Scan triggers automatically and handles HTTP 500 cleanly
    expect(await screen.findByText('Không thể xử lý lúc này', {}, { timeout: 5000 })).toBeInTheDocument();
    expect(scanBodies.length).toBeGreaterThanOrEqual(1);
    expect(scanBodies[0].liveness_frames).toHaveLength(4);

    // 2. Retry via manual mode -> network disconnect shows clear offline state
    fireEvent.click(screen.getByRole('button', { name: 'Thủ công' }));
    fireEvent.click(screen.getByRole('button', { name: /Nhận diện & Chấm công/i }));
    expect(await screen.findByText('Mất kết nối máy chủ', {}, { timeout: 4000 })).toBeInTheDocument();

    // 3. Retry again WITHOUT page reload -> succeeds cleanly for NV081
    fireEvent.click(screen.getByRole('button', { name: /Nhận diện & Chấm công/i }));
    expect(await screen.findByText('CHẤM CÔNG THÀNH CÔNG', {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByText('Trac The')).toBeInTheDocument();
  }, 20000);

  it('D. SUCCESS_WITH_WARNING: shows CHẤM CÔNG THÀNH CÔNG + separate R1–R8 warning box (NEVER blocked) and preserves idempotency request_id', async () => {
    getUserMediaMock.mockResolvedValue({
      getTracks: () => [{ stop: stopTrackMock, onended: null }],
      getVideoTracks: () => [
        { stop: stopTrackMock, onended: null, getSettings: () => ({ deviceId: 'cam-1' }) },
      ],
    });

    const MANUAL_STATUS = {
      ...MOCK_STATUS,
      kiosk_config: { ...MOCK_STATUS.kiosk_config, auto_punch_enabled: false },
    };

    const capturedReqIds: string[] = [];
    const capturedHeaders: Array<string | null> = [];
    let scanIndex = 0;

    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/kiosk/status')) return { ok: true, status: 200, json: async () => MANUAL_STATUS };
      if (url.includes('/kiosk/preview')) return { ok: true, status: 200, json: async () => MOCK_PREVIEW_OK };
      if (url.includes('/kiosk/recent')) return { ok: true, status: 200, json: async () => MOCK_RECENT };
      if (url.includes('/kiosk/scan')) {
        scanIndex += 1;
        if (init?.body && typeof init.body === 'string') {
          const parsed = JSON.parse(init.body);
          if (parsed.request_id) capturedReqIds.push(parsed.request_id);
        }
        const hdrs = new Headers(init?.headers || {});
        capturedHeaders.push(hdrs.get('X-Idempotency-Key'));

        if (scanIndex === 1) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              status: 'recognition_success',
              recognized: true,
              action: 'check_in',
              result: 'success',
              failure_code: null,
              message: 'Chấm công vào (CHECK-IN) thành công lúc 08:15:00.',
              employee: {
                employee_id: 'NV007',
                full_name: 'Nguyễn Văn An',
                department_id: 'DEPT_SALES',
                department_name: 'Kinh doanh',
                position: 'Nhân viên Kinh doanh',
              },
              attendance: {
                id: 501,
                work_date: '2026-12-06',
                check_in: '2026-12-06 08:15:00',
                check_out: null,
                status: 'present',
                source: 'face_kiosk',
                work_classification: 'weekend_unscheduled',
                review_status: 'pending_review',
              },
              review_status: 'pending_review',
              needs_hr_review: true,
              work_classification: 'weekend_unscheduled',
              warnings: [
                {
                  anomaly_id: 91,
                  rule_code: 'R7',
                  anomaly_type: 'weekend_punch',
                  severity: 'low',
                  title: 'Chấm công ngày nghỉ/lễ',
                  message:
                    'Phát hiện bất thường R7 – Chấm công vào Chủ Nhật khi chưa có lịch phân công. Bản ghi đã được lưu và đang chờ HR/Manager xem xét.',
                  review_status: 'pending_review',
                  needs_hr_review: true,
                  source: 'rule_engine',
                },
              ],
              warning_rule_codes: ['R7'],
              has_warnings: true,
              warning_evaluation_status: 'ok',
              idempotent_replay: false,
              similarity_score: 0.85,
              liveness: { implemented: false, status: 'not_checked', note: 'Chưa bật Liveness' },
              cooldown_seconds: 60,
              server_time: '2026-12-06 08:15:00',
            }),
          };
        }

        return {
          ok: true,
          status: 200,
          json: async () => ({
            status: 'recognition_success',
            recognized: true,
            action: 'check_out',
            result: 'success',
            failure_code: null,
            message: 'Chấm công ra (CHECK-OUT) thành công lúc 11:00:00.',
            employee: {
              employee_id: 'NV007',
              full_name: 'Nguyễn Văn An',
              department_id: 'DEPT_SALES',
              department_name: 'Kinh doanh',
              position: 'Nhân viên Kinh doanh',
            },
            attendance: {
              id: 501,
              work_date: '2026-12-06',
              check_in: '2026-12-06 08:15:00',
              check_out: '2026-12-06 11:00:00',
              status: 'present',
              source: 'face_kiosk',
              work_classification: 'weekend_unscheduled',
              review_status: 'pending_review',
            },
            review_status: 'pending_review',
            needs_hr_review: true,
            work_classification: 'weekend_unscheduled',
            warnings: [
              {
                anomaly_id: 92,
                rule_code: 'R3',
                anomaly_type: 'low_hours',
                severity: 'low',
                title: 'Làm thiếu giờ chuẩn',
                message:
                  'Phát hiện bất thường R3 – Số giờ làm dưới 7 giờ. Bản ghi đã được lưu và đang chờ HR/Manager xem xét.',
                review_status: 'pending_review',
                needs_hr_review: true,
                source: 'rule_engine',
              },
            ],
            warning_rule_codes: ['R3'],
            has_warnings: true,
            warning_evaluation_status: 'ok',
            idempotent_replay: false,
            similarity_score: 0.86,
            liveness: { implemented: false, status: 'not_checked', note: 'Chưa bật Liveness' },
            cooldown_seconds: 60,
            server_time: '2026-12-06 11:00:00',
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({ status: 'ok' }) };
    });

    render(<App />);
    expect(await screen.findByText('CAMERA LIVE')).toBeInTheDocument();

    // 1. Unscheduled Sunday Check-in -> SUCCESS_WITH_WARNING + R7 warning box (ZERO rejection!)
    fireEvent.click(screen.getByRole('button', { name: /Nhận diện & Chấm công/i }));
    expect(await screen.findByTestId('kiosk-status-success-warning')).toBeInTheDocument();
    expect(screen.getByText('CHẤM CÔNG THÀNH CÔNG')).toBeInTheDocument();
    expect(screen.getByText('Đã ghi nhận')).toBeInTheDocument();
    expect(screen.getByTestId('kiosk-pending-review-badge')).toHaveTextContent('Chờ HR/Manager xem xét');
    expect(screen.getByTestId('kiosk-attendance-warnings')).toHaveTextContent('R7');
    expect(screen.getByTestId('kiosk-attendance-warnings')).toHaveTextContent('Chủ Nhật');
    expect(screen.queryByTestId('kiosk-status-failure')).not.toBeInTheDocument();
    expect(capturedReqIds).toHaveLength(1);
    expect(capturedHeaders[0]).toBe(capturedReqIds[0]);

    // 2. Reset and trigger early Check-out with R3 warning -> SUCCESS_WITH_WARNING + R3 warning
    fireEvent.click(screen.getByRole('button', { name: 'Sẵn sàng lượt tiếp theo' }));
    fireEvent.click(screen.getByRole('button', { name: /Nhận diện & Chấm công/i }));
    expect(await screen.findByText('Check-out (Ra ca)')).toBeInTheDocument();
    expect(screen.getByText('CHẤM CÔNG THÀNH CÔNG')).toBeInTheDocument();
    expect(screen.getByTestId('kiosk-attendance-warnings')).toHaveTextContent('R3');
    expect(capturedReqIds).toHaveLength(2);
    expect(capturedReqIds[0]).not.toBe(capturedReqIds[1]);
  });
});
