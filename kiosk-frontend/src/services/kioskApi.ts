import {
  KioskActivateResponse,
  KioskPreviewResponse,
  KioskRecentSummaryResponse,
  KioskScanResponse,
  KioskStatusResponse,
} from '../types/kiosk';

const API_BASE = (import.meta.env?.VITE_API_BASE_URL as string | undefined) || '/api';

export class KioskApiError extends Error {
  status: number;
  isNetworkError: boolean;

  constructor(message: string, status: number, isNetworkError = false) {
    super(message);
    this.status = status;
    this.isNetworkError = isNetworkError;
  }
}

async function kioskFetch<T>(
  path: string,
  options: RequestInit = {},
  allowAutoRefresh = true
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (options.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const url = path.startsWith('http')
    ? path
    : `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;

  let resp: Response;
  try {
    resp = await fetch(url, {
      ...options,
      headers,
      // Strict HttpOnly Kiosk device cookies — NEVER store device secrets or HR JWT in JS!
      credentials: 'include',
    });
  } catch (err) {
    const isAbort = err instanceof Error && err.name === 'AbortError';
    throw new KioskApiError(
      isAbort
        ? 'Hết thời gian phản hồi từ máy chủ chấm công. Vui lòng thử lại.'
        : 'Không kết nối được Backend. Vui lòng kiểm tra kết nối mạng.',
      0,
      true
    );
  }

  // If access cookie expired (e.g. after browser restart), transparently rotate once via HttpOnly refresh cookie
  if (
    resp.status === 401 &&
    allowAutoRefresh &&
    !path.includes('/kiosk/activate') &&
    !path.includes('/kiosk/session/refresh') &&
    !path.includes('/kiosk/session/logout')
  ) {
    try {
      const refreshResp = await fetch(`${API_BASE}/kiosk/session/refresh`, {
        method: 'POST',
        credentials: 'include',
      });
      if (refreshResp.ok) {
        return kioskFetch<T>(path, options, false);
      }
      if (refreshResp.status === 403) {
        let disabledDetail = 'Thiết bị Kiosk đã bị vô hiệu hóa hoặc thu hồi.';
        try {
          const body = await refreshResp.json();
          if (typeof body?.detail === 'string') {
            disabledDetail = body.detail;
          }
        } catch {
          // ignore
        }
        throw new KioskApiError(disabledDetail, 403, false);
      }
    } catch (refreshErr) {
      if (refreshErr instanceof KioskApiError) {
        throw refreshErr;
      }
      // Fall through to original 401 handling
    }
  }

  if (!resp.ok) {
    let detail = `Lỗi máy chủ (${resp.status})`;
    try {
      const body = await resp.json();
      if (typeof body?.detail === 'string') {
        detail = body.detail;
      } else if (Array.isArray(body?.detail) && body.detail[0]?.msg) {
        detail = body.detail[0].msg;
      }
    } catch {
      // Ignore JSON parsing failure
    }
    throw new KioskApiError(detail, resp.status, false);
  }

  return (await resp.json()) as T;
}

export async function getKioskStatus(): Promise<KioskStatusResponse> {
  return kioskFetch<KioskStatusResponse>('/kiosk/status', { method: 'GET' });
}

export async function activateKiosk(
  kioskDeviceId: string,
  pairingCode: string
): Promise<KioskActivateResponse> {
  return kioskFetch<KioskActivateResponse>(
    '/kiosk/activate',
    {
      method: 'POST',
      body: JSON.stringify({
        kiosk_device_id: kioskDeviceId.trim().toUpperCase(),
        pairing_code: pairingCode.trim().toUpperCase(),
      }),
    },
    false
  );
}

export async function previewKioskFrame(imageDataUrl: string): Promise<KioskPreviewResponse> {
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), 6000);
  try {
    return await kioskFetch<KioskPreviewResponse>('/kiosk/preview', {
      method: 'POST',
      body: JSON.stringify({ image: imageDataUrl }),
      signal: controller.signal,
    });
  } finally {
    window.clearTimeout(timeoutId);
  }
}

export async function getKioskRecent(limit = 20): Promise<KioskRecentSummaryResponse> {
  return kioskFetch<KioskRecentSummaryResponse>(`/kiosk/recent?limit=${limit}`, {
    method: 'GET',
  });
}

export async function scanFaceFrame(
  imageDataUrl: string,
  livenessFrames?: string[],
  requestId?: string
): Promise<KioskScanResponse> {
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), 15000);
  try {
    const bodyPayload: { image: string; liveness_frames?: string[]; request_id?: string } = {
      image: imageDataUrl,
    };
    if (livenessFrames && livenessFrames.length > 0) {
      bodyPayload.liveness_frames = livenessFrames;
    }
    const headers: Record<string, string> = {};
    if (requestId) {
      bodyPayload.request_id = requestId;
      headers['X-Idempotency-Key'] = requestId;
    }
    return await kioskFetch<KioskScanResponse>('/kiosk/scan', {
      method: 'POST',
      headers,
      body: JSON.stringify(bodyPayload),
      signal: controller.signal,
    });
  } finally {
    window.clearTimeout(timeoutId);
  }
}

export async function refreshKioskSession(): Promise<{ status: string }> {
  return kioskFetch<{ status: string }>(
    '/kiosk/session/refresh',
    { method: 'POST' },
    false
  );
}

export async function logoutKioskDevice(): Promise<{ status: string }> {
  return kioskFetch<{ status: string }>(
    '/kiosk/session/logout',
    { method: 'POST' },
    false
  );
}
