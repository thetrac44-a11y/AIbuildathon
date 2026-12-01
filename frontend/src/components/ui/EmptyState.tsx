import React from 'react';
import { Inbox } from 'lucide-react';

export interface EmptyStateProps {
  title: string;
  description?: string;
  icon?: React.ReactNode;
  action?: React.ReactNode;
}

export const EmptyState: React.FC<EmptyStateProps> = ({ title, description, icon, action }) => {
  return (
    <div className="rounded-card border border-dashed border-slate-300/90 bg-white px-6 py-10 text-center shadow-card">
      <div className="mx-auto w-12 h-12 rounded-xl bg-slate-100 border border-brand-border flex items-center justify-center text-slate-400 mb-3.5">
        {icon || <Inbox className="w-5 h-5" />}
      </div>
      <h4 className="text-sm font-semibold text-slate-900">{title}</h4>
      {description && (
        <p className="mt-1.5 text-xs text-slate-500 max-w-md mx-auto leading-relaxed">
          {description}
        </p>
      )}
      {action && <div className="mt-4 flex justify-center">{action}</div>}
    </div>
  );
};
