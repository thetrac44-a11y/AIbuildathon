import { createClient, SupabaseClient } from '@supabase/supabase-js';

export interface PublicAuthConfig {
  supabase_auth_enabled: boolean;
  auth_migration_mode: 'hybrid' | 'supabase_only' | string;
  supabase_url: string | null;
  supabase_anon_key: string | null;
  redirect_url: string;
  reset_password_redirect_url: string;
  invite_expiry_seconds: number;
  smtp_configured: boolean;
  client_ready: boolean;
}

export interface ParsedAuthCallback {
  accessToken: string | null;
  refreshToken: string | null;
  tokenHash: string | null;
  code: string | null;
  type: string | null;
  error: string | null;
  errorCode: string | null;
  errorDescription: string | null;
}

export interface PasswordValidationResult {
  valid: boolean;
  checks: {
    minLength: boolean;
    hasUpper: boolean;
    hasLower: boolean;
    hasNumber: boolean;
  };
  message?: string;
}

let cachedClient: SupabaseClient | null = null;
let cachedKey = '';
let testOverrideClient: SupabaseClient | null | undefined = undefined;

function readEnvCredentials(): { url: string; anonKey: string } {
  const url = ((import.meta.env?.VITE_SUPABASE_URL as string | undefined) || '').trim().replace(/\/+$/, '');
  const anonKey = (
    (import.meta.env?.VITE_SUPABASE_ANON_KEY as string | undefined) ||
    (import.meta.env?.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined) ||
    ''
  ).trim();
  return { url, anonKey };
}

function buildClient(url: string, anonKey: string): SupabaseClient {
  const cacheKey = `${url}::${anonKey}`;
  if (cachedClient && cachedKey === cacheKey) {
    return cachedClient;
  }
  // Security: NEVER pass a secret/service_role key in the browser!
  if (anonKey.startsWith('sb_secret_')) {
    throw new Error('SECURITY ERROR: Không được sử dụng SUPABASE_SECRET_KEY ở Frontend.');
  }
  cachedClient = createClient(url, anonKey, {
    auth: {
      persistSession: true,
      autoRefreshToken: true,
      detectSessionInUrl: false,
    },
  });
  cachedKey = cacheKey;
  return cachedClient;
}

export function getSupabaseClient(): SupabaseClient | null {
  if (testOverrideClient !== undefined) {
    return testOverrideClient;
  }
  if (cachedClient) {
    return cachedClient;
  }
  const { url, anonKey } = readEnvCredentials();
  if (!url || !anonKey) {
    return null;
  }
  return buildClient(url, anonKey);
}

export function initSupabaseClientFromConfig(config: PublicAuthConfig | null): SupabaseClient | null {
  if (testOverrideClient !== undefined) {
    return testOverrideClient;
  }
  const envCreds = readEnvCredentials();
  const url = (envCreds.url || config?.supabase_url || '').trim().replace(/\/+$/, '');
  const anonKey = (envCreds.anonKey || config?.supabase_anon_key || '').trim();
  if (!config?.supabase_auth_enabled && !envCreds.url) {
    return null;
  }
  if (!url || !anonKey) {
    return null;
  }
  return buildClient(url, anonKey);
}

export function isSupabaseClientConfigured(): boolean {
  return getSupabaseClient() !== null;
}

/** Strictly for Vitest unit tests to inject a mocked Supabase client. */
export function setSupabaseClientForTests(client: SupabaseClient | null | undefined): void {
  testOverrideClient = client;
  if (client === undefined) {
    cachedClient = null;
    cachedKey = '';
  }
}

export function parseAuthCallbackUrl(search: string, hash: string): ParsedAuthCallback {
  const queryParams = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
  const hashClean = hash.startsWith('#') ? hash.slice(1) : hash;
  const hashParams = new URLSearchParams(hashClean);

  const pick = (key: string): string | null => {
    const val = hashParams.get(key) || queryParams.get(key);
    return val ? val.trim() : null;
  };

  return {
    accessToken: pick('access_token'),
    refreshToken: pick('refresh_token'),
    tokenHash: pick('token_hash'),
    code: pick('code'),
    type: pick('type'),
    error: pick('error'),
    errorCode: pick('error_code'),
    errorDescription: pick('error_description'),
  };
}

export function validateStrongPassword(password: string): PasswordValidationResult {
  const checks = {
    minLength: password.length >= 8,
    hasUpper: /[A-Z]/.test(password),
    hasLower: /[a-z]/.test(password),
    hasNumber: /\d/.test(password),
  };

  if (!checks.minLength) {
    return { valid: false, checks, message: 'Mật khẩu phải có tối thiểu 8 ký tự.' };
  }
  if (!checks.hasUpper) {
    return { valid: false, checks, message: 'Mật khẩu phải chứa ít nhất 1 chữ cái in hoa (A-Z).' };
  }
  if (!checks.hasLower) {
    return { valid: false, checks, message: 'Mật khẩu phải chứa ít nhất 1 chữ cái in thường (a-z).' };
  }
  if (!checks.hasNumber) {
    return { valid: false, checks, message: 'Mật khẩu phải chứa ít nhất 1 chữ số (0-9).' };
  }
  return { valid: true, checks };
}
