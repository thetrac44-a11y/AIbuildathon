import React from 'react';
import { Search, X } from 'lucide-react';

export interface FilterOption {
  value: string;
  label: string;
}

export interface FilterBarProps {
  searchPlaceholder?: string;
  searchValue?: string;
  onSearchChange?: (val: string) => void;
  selectLabel?: string;
  selectValue?: string;
  selectOptions?: FilterOption[];
  onSelectChange?: (val: string) => void;
  actions?: React.ReactNode;
}

export const FilterBar: React.FC<FilterBarProps> = ({
  searchPlaceholder = 'Tìm theo mã hoặc họ tên...',
  searchValue = '',
  onSearchChange,
  selectLabel,
  selectValue,
  selectOptions,
  onSelectChange,
  actions,
}) => {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-brand-border bg-white p-3.5 shadow-card">
      <div className="flex flex-wrap items-center gap-2.5 flex-1 min-w-0">
        {onSearchChange && (
          <div className="relative flex-1 min-w-[220px] max-w-sm">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={searchValue}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder={searchPlaceholder}
              className="w-full h-9 pl-9 pr-8 text-xs rounded-control border border-brand-border bg-slate-50/70 text-slate-900 placeholder:text-slate-400 transition-colors hover:border-slate-300 focus:bg-white focus:outline-none focus:border-brand-blue focus:ring-2 focus:ring-brand-blue/15"
            />
            {searchValue && (
              <button
                type="button"
                aria-label="Xóa từ khóa"
                onClick={() => onSearchChange('')}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        )}
        {selectOptions && onSelectChange && (
          <div className="flex items-center gap-2 shrink-0">
            {selectLabel && (
              <span className="text-xs font-medium text-slate-500 whitespace-nowrap">
                {selectLabel}:
              </span>
            )}
            <select
              value={selectValue}
              onChange={(e) => onSelectChange(e.target.value)}
              className="h-9 px-3 text-xs rounded-control border border-brand-border bg-slate-50/70 text-slate-800 font-medium transition-colors hover:border-slate-300 focus:bg-white focus:outline-none focus:border-brand-blue focus:ring-2 focus:ring-brand-blue/15"
            >
              {selectOptions.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
};
