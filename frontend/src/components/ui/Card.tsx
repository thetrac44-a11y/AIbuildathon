import React from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, CheckCircle2, ChevronRight, Info, TriangleAlert, X } from 'lucide-react';

export interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  padding?: 'none' | 'sm' | 'md' | 'lg';
}

export const Card: React.FC<CardProps> = ({ padding = 'md', className = '', children, ...rest }) => {
  const pad = {
    none: '',
    sm: 'p-4',
    md: 'p-5',
    lg: 'p-6',
  }[padding];
  return (
    <div
      className={`rounded-card border border-brand-border bg-white shadow-card ${pad} ${className}`}
      {...rest}
    >
      {children}
    </div>
  );
};

export interface BreadcrumbItem {
  label: string;
  to?: string;
}

export const Breadcrumb: React.FC<{ items: BreadcrumbItem[] }> = ({ items }) => (
  <nav aria-label="Breadcrumb" className="flex items-center gap-1 text-[11px] text-slate-500">
    {items.map((item, idx) => {
      const isLast = idx === items.length - 1;
      return (
        <React.Fragment key={`${item.label}-${idx}`}>
          {idx > 0 && <ChevronRight className="w-3 h-3 text-slate-400 shrink-0" />}
          {item.to && !isLast ? (
            <Link to={item.to} className="hover:text-brand-blue transition-colors truncate">
              {item.label}
            </Link>
          ) : (
            <span className={isLast ? 'font-medium text-slate-700 truncate' : 'truncate'}>
              {item.label}
            </span>
          )}
        </React.Fragment>
      );
    })}
  </nav>
);

export interface PageHeaderProps {
  title: string;
  subtitle?: string;
  description?: string;
  icon?: React.ReactNode;
  badge?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}

export const PageHeader: React.FC<PageHeaderProps> = ({
  title,
  subtitle,
  description,
  icon,
  badge,
  actions,
  className = '',
}) => {
  const descText = subtitle || description;
  return (
    <div
      className={`rounded-card border border-brand-border bg-white px-5 py-4 shadow-card flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 ${className}`}
    >
      <div className="flex items-start gap-3 min-w-0">
        {icon && (
          <div className="w-10 h-10 rounded-xl bg-blue-50 text-brand-blue border border-blue-100/80 flex items-center justify-center shrink-0">
            {icon}
          </div>
        )}
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-slate-900 tracking-tight">{title}</h2>
            {badge}
          </div>
          {descText && <p className="text-xs text-slate-500 leading-relaxed">{descText}</p>}
        </div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2 shrink-0">{actions}</div>}
    </div>
  );
};

export interface SectionHeaderProps {
  title: string;
  subtitle?: string;
  icon?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}

export const SectionHeader: React.FC<SectionHeaderProps> = ({
  title,
  subtitle,
  icon,
  actions,
  className = '',
}) => (
  <div className={`flex flex-wrap items-center justify-between gap-3 ${className}`}>
    <div className="flex items-center gap-2.5 min-w-0">
      {icon && (
        <div className="w-8 h-8 rounded-lg bg-slate-100 text-slate-700 flex items-center justify-center shrink-0">
          {icon}
        </div>
      )}
      <div className="min-w-0">
        <h3 className="text-sm font-semibold text-slate-900 tracking-tight">{title}</h3>
        {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
      </div>
    </div>
    {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
  </div>
);

export type AlertVariant = 'info' | 'success' | 'warning' | 'danger' | 'ai';

export interface AlertProps {
  variant?: AlertVariant;
  title?: string;
  icon?: React.ReactNode;
  children: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
}

const alertStyles: Record<AlertVariant, { box: string; iconColor: string; icon: React.ReactNode }> = {
  info: {
    box: 'border-sky-200 bg-sky-50/70 text-sky-900',
    iconColor: 'text-brand-info',
    icon: <Info className="w-4 h-4 shrink-0 mt-0.5" />,
  },
  success: {
    box: 'border-emerald-200 bg-emerald-50/70 text-emerald-900',
    iconColor: 'text-brand-green',
    icon: <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />,
  },
  warning: {
    box: 'border-amber-200 bg-amber-50/80 text-amber-900',
    iconColor: 'text-brand-amber',
    icon: <TriangleAlert className="w-4 h-4 shrink-0 mt-0.5" />,
  },
  danger: {
    box: 'border-red-200 bg-red-50/80 text-red-900',
    iconColor: 'text-brand-red',
    icon: <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />,
  },
  ai: {
    box: 'border-cyan-200 bg-cyan-50/70 text-cyan-950',
    iconColor: 'text-brand-cyan',
    icon: <Info className="w-4 h-4 shrink-0 mt-0.5" />,
  },
};

export const Alert: React.FC<AlertProps> = ({
  variant = 'info',
  title,
  icon,
  children,
  action,
  className = '',
}) => {
  const cfg = alertStyles[variant];
  return (
    <div
      className={`rounded-card border px-4 py-3 flex items-start justify-between gap-3 text-xs ${cfg.box} ${className}`}
    >
      <div className="flex items-start gap-2.5 min-w-0">
        <span className={`${cfg.iconColor} shrink-0 mt-0.5`}>{icon ?? cfg.icon}</span>
        <div className="min-w-0 space-y-0.5">
          {title && <p className="font-semibold">{title}</p>}
          <div className="leading-relaxed opacity-90">{children}</div>
        </div>
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
};

export interface TabOption {
  id: string;
  label: string;
  count?: number;
  icon?: React.ReactNode;
}

export interface TabsProps {
  tabs: TabOption[];
  activeId: string;
  onChange: (id: string) => void;
  className?: string;
}

export const Tabs: React.FC<TabsProps> = ({ tabs, activeId, onChange, className = '' }) => (
  <div
    role="tablist"
    className={`inline-flex flex-wrap items-center gap-1 p-1 rounded-xl bg-slate-100 border border-brand-border ${className}`}
  >
    {tabs.map((tab) => {
      const active = tab.id === activeId;
      return (
        <button
          key={tab.id}
          type="button"
          role="tab"
          aria-selected={active}
          onClick={() => onChange(tab.id)}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
            active
              ? 'bg-white text-slate-900 shadow-xs'
              : 'text-slate-600 hover:text-slate-900 hover:bg-white/50'
          }`}
        >
          {tab.icon}
          <span>{tab.label}</span>
          {typeof tab.count === 'number' && (
            <span
              className={`px-1.5 py-0.5 rounded-full text-[10px] font-semibold tabular-nums ${
                active ? 'bg-blue-50 text-brand-blue' : 'bg-slate-200/80 text-slate-600'
              }`}
            >
              {tab.count}
            </span>
          )}
        </button>
      );
    })}
  </div>
);

export interface ModalProps {
  isOpen: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  maxWidthClass?: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
}

export const Modal: React.FC<ModalProps> = ({
  isOpen,
  onClose,
  title,
  subtitle,
  maxWidthClass = 'max-w-lg',
  children,
  footer,
}) => {
  if (!isOpen) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 backdrop-blur-[1px] p-4"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        onClick={(e) => e.stopPropagation()}
        className={`animate-ui-enter w-full ${maxWidthClass} max-h-[90vh] flex flex-col rounded-card border border-brand-border bg-white shadow-popover overflow-hidden`}
      >
        <div className="px-5 py-4 border-b border-brand-border flex items-start justify-between gap-3 shrink-0">
          <div className="min-w-0">
            <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
            {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
          </div>
          <button
            type="button"
            aria-label="Đóng cửa sổ"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="p-5 overflow-y-auto flex-1">{children}</div>
        {footer && (
          <div className="px-5 py-3.5 border-t border-brand-border bg-slate-50/70 flex items-center justify-end gap-2 shrink-0">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
};

export interface DrawerProps {
  isOpen: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  widthClass?: string;
  children: React.ReactNode;
}

export const Drawer: React.FC<DrawerProps> = ({
  isOpen,
  onClose,
  title,
  subtitle,
  widthClass = 'max-w-xl',
  children,
}) => {
  if (!isOpen) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-[1px]" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        onClick={(e) => e.stopPropagation()}
        className={`animate-ui-enter relative w-full ${widthClass} h-full bg-white border-l border-brand-border shadow-popover flex flex-col`}
      >
        <div className="px-5 py-4 border-b border-brand-border flex items-start justify-between gap-3 shrink-0">
          <div className="min-w-0">
            <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
            {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
          </div>
          <button
            type="button"
            aria-label="Đóng ngăn chi tiết"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="p-5 overflow-y-auto flex-1">{children}</div>
      </div>
    </div>
  );
};
