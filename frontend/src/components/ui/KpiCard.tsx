import React from 'react';
import { Activity, AlertTriangle, CheckCircle2, Info, ShieldAlert } from 'lucide-react';

export type KpiTone = 'blue' | 'teal' | 'cyan' | 'amber' | 'red' | 'green';

export interface KpiCardProps {
  title: string;
  value: string | number;
  subtitle?: string;
  tooltip?: string;
  tone?: KpiTone;
  icon?: React.ReactNode;
  onClick?: () => void;
}

const toneClasses: Record<KpiTone, { iconBg: string; defaultIcon: React.ReactNode }> = {
  blue: {
    iconBg: 'bg-blue-50 text-brand-blue border border-blue-100',
    defaultIcon: <Activity className="w-4 h-4" />,
  },
  teal: {
    iconBg: 'bg-cyan-50 text-brand-teal border border-cyan-100',
    defaultIcon: <Activity className="w-4 h-4" />,
  },
  cyan: {
    iconBg: 'bg-cyan-50 text-brand-cyan border border-cyan-100',
    defaultIcon: <Activity className="w-4 h-4" />,
  },
  amber: {
    iconBg: 'bg-amber-50 text-brand-amber border border-amber-100',
    defaultIcon: <AlertTriangle className="w-4 h-4" />,
  },
  red: {
    iconBg: 'bg-red-50 text-brand-red border border-red-100',
    defaultIcon: <ShieldAlert className="w-4 h-4" />,
  },
  green: {
    iconBg: 'bg-emerald-50 text-brand-green border border-emerald-100',
    defaultIcon: <CheckCircle2 className="w-4 h-4" />,
  },
};

export const KpiCard: React.FC<KpiCardProps> = ({
  title,
  value,
  subtitle,
  tooltip,
  tone = 'blue',
  icon,
  onClick,
}) => {
  const cfg = toneClasses[tone] ?? toneClasses.blue;
  return (
    <div
      onClick={onClick}
      title={tooltip}
      role={onClick ? 'button' : undefined}
      tabIndex={onClick ? 0 : undefined}
      onKeyDown={
        onClick
          ? (e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onClick();
              }
            }
          : undefined
      }
      className={`h-full flex flex-col justify-between rounded-card border border-brand-border bg-white p-5 shadow-card transition-all duration-150 ${
        onClick
          ? 'cursor-pointer hover:border-brand-blue/40 hover:shadow-card-hover'
          : ''
      }`}
    >
      <div className="flex items-start justify-between gap-2 mb-3">
        <div
          className={`w-9 h-9 rounded-lg flex items-center justify-center shrink-0 ${cfg.iconBg}`}
        >
          {icon || cfg.defaultIcon}
        </div>
        {tooltip && (
          <span
            className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-400 hover:text-slate-600 transition-colors"
            title={tooltip}
          >
            <Info className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Công thức</span>
          </span>
        )}
      </div>
      <div>
        <p className="text-xs font-medium text-slate-500 leading-snug">{title}</p>
        <p className="mt-1.5 text-2xl font-bold text-slate-900 tracking-tight tabular-nums leading-none">
          {value}
        </p>
        {subtitle ? (
          <p className="mt-2 text-xs text-slate-500 leading-snug">{subtitle}</p>
        ) : (
          <div className="mt-2 h-4" aria-hidden="true" />
        )}
      </div>
    </div>
  );
};
