import React from 'react';
import { AlertCircle, RefreshCw } from 'lucide-react';

export interface ErrorStateProps {
  title?: string;
  message: string;
  onRetry?: () => void;
}

export const ErrorState: React.FC<ErrorStateProps> = ({
  title = 'Không thể tải dữ liệu',
  message,
  onRetry,
}) => {
  return (
    <div
      role="alert"
      className="rounded-card border border-red-200 bg-red-50/80 px-4 py-3.5 flex flex-wrap items-start justify-between gap-4 shadow-card"
    >
      <div className="flex items-start gap-3 min-w-0">
        <div className="w-8 h-8 rounded-lg bg-red-100 text-brand-red flex items-center justify-center shrink-0">
          <AlertCircle className="w-4 h-4" />
        </div>
        <div className="min-w-0">
          <h4 className="text-xs font-semibold text-red-900">{title}</h4>
          <p className="mt-0.5 text-xs text-red-700 leading-relaxed">{message}</p>
        </div>
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg bg-white border border-red-200 text-xs font-semibold text-brand-red hover:bg-red-50 transition-colors shrink-0"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Thử lại
        </button>
      )}
    </div>
  );
};
