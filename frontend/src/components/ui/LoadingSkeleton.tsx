import React from 'react';

export const LoadingSkeleton: React.FC<{ rows?: number }> = ({ rows = 3 }) => {
  return (
    <div
      data-testid="loading-skeleton"
      className="rounded-card border border-brand-border bg-white p-5 space-y-3 shadow-card animate-pulse"
    >
      <div className="flex items-center justify-between gap-4 pb-2 border-b border-slate-100">
        <div className="h-4 w-44 rounded-md bg-slate-200/80" />
        <div className="h-7 w-24 rounded-lg bg-slate-100" />
      </div>
      {Array.from({ length: rows }).map((_, idx) => (
        <div key={idx} className="h-10 w-full rounded-lg bg-slate-100/90" />
      ))}
    </div>
  );
};
