import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { ApiError, apiFetch, getStoredToken, setStoredToken } from '../lib/api';
import {
  getSupabaseClient,
  initSupabaseClientFromConfig,
  PublicAuthConfig,
} from '../lib/supabase';
import { UserRole } from '../types/navigation';
import {
  buildAvailablePeriods,
  getCurrentPeriodInVietnam,
  PeriodOption,
} from '../utils/periods';

export interface AuthUser {
  user_id: string;
  username: string;
  employee_id: string;
  full_name: string;
  role: UserRole;
  department_id: string;
  department_name: string;
  position: string;
  manager_id?: string | null;
  manager_name?: string | null;
  start_date: string;
  annual_leave_balance: number;
  used_annual_leave: number;
  remaining_annual_leave: number;
  employment_status: string;
  email?: string | null;
  phone?: string | null;
  must_change_password: boolean;
  auth_user_id?: string | null;
  auth_status?: string;
  auth_provider?: 'supabase' | 'legacy' | string;
  invited_at?: string | null;
  activated_at?: string | null;
  permissions?: string[];
  allowed_screens: string[];
}

export interface ToastMessage {
  id: number;
  type: 'success' | 'error' | 'info';
  text: string;
}

export const AVAILABLE_PERIODS: PeriodOption[] = buildAvailablePeriods();

interface AuthContextValue {
  user: AuthUser | null;
  isLoadingAuth: boolean;
  authConfig: PublicAuthConfig | null;
  selectedPeriod: string;
  availablePeriods: PeriodOption[];
  setSelectedPeriod: (period: string) => void;
  login: (username: string, password: string) => Promise<AuthUser>;
  logout: () => Promise<void>;
  refreshProfile: () => Promise<AuthUser | null>;
  applyAuthenticatedUser: (user: AuthUser, accessToken?: string | null) => void;
  toasts: ToastMessage[];
  showToast: (text: string, type?: 'success' | 'error' | 'info') => void;
  dismissToast: (id: number) => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export const AuthProvider: React.FC<{
  initialTestUser?: AuthUser | null;
  initialPeriod?: string;
  children: React.ReactNode;
}> = ({ initialTestUser, initialPeriod, children }) => {
  const [user, setUser] = useState<AuthUser | null>(initialTestUser ?? null);
  const [isLoadingAuth, setIsLoadingAuth] = useState<boolean>(initialTestUser === undefined);
  const [authConfig, setAuthConfig] = useState<PublicAuthConfig | null>(null);
  const [selectedPeriod, setSelectedPeriod] = useState<string>(
    () => initialPeriod ?? getCurrentPeriodInVietnam()
  );
  const availablePeriods = useMemo(
    () => buildAvailablePeriods({ includePeriod: selectedPeriod }),
    [selectedPeriod]
  );
  const [toasts, setToasts] = useState<ToastMessage[]>([]);

  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const showToast = useCallback(
    (text: string, type: 'success' | 'error' | 'info' = 'success') => {
      const id = Date.now() + Math.floor(Math.random() * 1000);
      setToasts((prev) => [...prev, { id, type, text }]);
      setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 4200);
    },
    []
  );

  const applyAuthenticatedUser = useCallback((nextUser: AuthUser, accessToken?: string | null) => {
    if (accessToken) {
      setStoredToken(accessToken);
    }
    setUser(nextUser);
    setIsLoadingAuth(false);
  }, []);

  const refreshProfile = useCallback(async (): Promise<AuthUser | null> => {
    let token = getStoredToken();
    const sb = getSupabaseClient();
    if (!token && sb) {
      try {
        const { data } = await sb.auth.getSession();
        if (data?.session?.access_token) {
          token = data.session.access_token;
          setStoredToken(token);
        }
      } catch {
        // Ignore session read error
      }
    }

    if (!token) {
      setUser(null);
      setIsLoadingAuth(false);
      return null;
    }
    try {
      const me = await apiFetch<AuthUser>('/auth/me');
      setUser(me);
      return me;
    } catch {
      setStoredToken(null);
      setUser(null);
      return null;
    } finally {
      setIsLoadingAuth(false);
    }
  }, []);

  useEffect(() => {
    if (initialTestUser !== undefined) {
      setIsLoadingAuth(false);
      return;
    }
    let active = true;
    (async () => {
      try {
        const cfg = await apiFetch<PublicAuthConfig>('/auth/config');
        if (active) {
          setAuthConfig(cfg);
          initSupabaseClientFromConfig(cfg);
        }
      } catch {
        // Public config fetch is optional for legacy tests
      }
      if (active) {
        await refreshProfile();
      }
    })();

    const sb = getSupabaseClient();
    const subscription = sb?.auth.onAuthStateChange((event, session) => {
      if (event === 'TOKEN_REFRESHED' && session?.access_token) {
        setStoredToken(session.access_token);
      } else if (event === 'SIGNED_OUT') {
        setStoredToken(null);
      }
    })?.data?.subscription;

    return () => {
      active = false;
      subscription?.unsubscribe();
    };
  }, [initialTestUser, refreshProfile]);

  const login = useCallback(
    async (username: string, password: string): Promise<AuthUser> => {
      const normalizedEmail = username.trim().toLowerCase();
      const sb = authConfig?.supabase_auth_enabled ? initSupabaseClientFromConfig(authConfig) : null;
      const isSupabaseOnly = authConfig?.auth_migration_mode === 'supabase_only';

      if (sb) {
        const { data, error } = await sb.auth.signInWithPassword({
          email: normalizedEmail,
          password,
        });

        if (!error && data?.session?.access_token) {
          setStoredToken(data.session.access_token);
          try {
            const me = await apiFetch<AuthUser>('/auth/me');
            setUser(me);
            showToast(`Xin chào ${me.full_name} (${me.role.toUpperCase()})`, 'success');
            return me;
          } catch (meErr) {
            await sb.auth.signOut().catch(() => {});
            setStoredToken(null);
            setUser(null);
            throw meErr;
          }
        }

        if (isSupabaseOnly) {
          throw new ApiError('Email hoặc mật khẩu không chính xác.', 401);
        }
        // In hybrid mode, fall back cleanly to legacy backend /auth/login for not-yet-migrated accounts
      }

      const res = await apiFetch<{ access_token: string; user: AuthUser }>('/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username: normalizedEmail, password }),
      });
      setStoredToken(res.access_token);
      setUser(res.user);
      showToast(`Xin chào ${res.user.full_name} (${res.user.role.toUpperCase()})`, 'success');
      return res.user;
    },
    [authConfig, showToast]
  );

  const logout = useCallback(async () => {
    try {
      await apiFetch('/auth/logout', { method: 'POST' });
    } catch {
      // Clear local session even if server logout fails
    } finally {
      const sb = getSupabaseClient();
      if (sb) {
        await sb.auth.signOut().catch(() => {});
      }
      setStoredToken(null);
      setUser(null);
      showToast('Đã đăng xuất an toàn.', 'info');
    }
  }, [showToast]);

  return (
    <AuthContext.Provider
      value={{
        user,
        isLoadingAuth,
        authConfig,
        selectedPeriod,
        availablePeriods,
        setSelectedPeriod,
        login,
        logout,
        refreshProfile,
        applyAuthenticatedUser,
        toasts,
        showToast,
        dismissToast,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside an AuthProvider');
  }
  return ctx;
}
