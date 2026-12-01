import React from 'react';

export type BadgeVariant =
  | 'approved'
  | 'pending'
  | 'rejected'
  | 'open'
  | 'confirmed'
  | 'dismissed'
  | 'high'
  | 'medium'
  | 'low'
  | 'info'
  | 'ai';

export interface StatusBadgeProps {
  label: string;
  variant?: BadgeVariant;
  showDot?: boolean;
}

const variantStyles: Record<BadgeVariant, { pill: string; dot: string }> = {
  approved: {
    pill: 'bg-emerald-50 text-emerald-700 border-emerald-200/80',
    dot: 'bg-brand-green',
  },
  confirmed: {
    pill: 'bg-emerald-50 text-emerald-700 border-emerald-200/80',
    dot: 'bg-brand-green',
  },
  low: {
    pill: 'bg-emerald-50 text-emerald-700 border-emerald-200/80',
    dot: 'bg-brand-green',
  },
  pending: {
    pill: 'bg-amber-50 text-amber-800 border-amber-200/90',
    dot: 'bg-brand-amber',
  },
  medium: {
    pill: 'bg-amber-50 text-amber-800 border-amber-200/90',
    dot: 'bg-brand-amber',
  },
  open: {
    pill: 'bg-amber-50 text-amber-800 border-amber-200/90',
    dot: 'bg-brand-amber',
  },
  rejected: {
    pill: 'bg-red-50 text-red-700 border-red-200/90',
    dot: 'bg-brand-red',
  },
  high: {
    pill: 'bg-red-50 text-red-700 border-red-200/90',
    dot: 'bg-brand-red',
  },
  dismissed: {
    pill: 'bg-slate-100 text-slate-600 border-slate-200',
    dot: 'bg-slate-400',
  },
  info: {
    pill: 'bg-sky-50 text-sky-700 border-sky-200/90',
    dot: 'bg-brand-info',
  },
  ai: {
    pill: 'bg-cyan-50 text-cyan-800 border-cyan-200/90',
    dot: 'bg-brand-cyan',
  },
};

export const StatusBadge: React.FC<StatusBadgeProps> = ({
  label,
  variant = 'info',
  showDot = true,
}) => {
  const style = variantStyles[variant] ?? variantStyles.info;
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold border whitespace-nowrap ${style.pill}`}
    >
      {showDot && <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${style.dot}`} aria-hidden="true" />}
      <span>{label}</span>
    </span>
  );
};
