import React from 'react';
import { Search, X } from 'lucide-react';

export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  error?: string;
  helperText?: string;
}

export const Input: React.FC<InputProps> = ({
  label,
  error,
  helperText,
  required,
  id,
  className = '',
  ...rest
}) => {
  const inputId = id || (label ? `input-${label.toLowerCase().replace(/\s+/g, '-')}` : undefined);
  return (
    <div className="space-y-1">
      {label && (
        <label htmlFor={inputId} className="block text-xs font-medium text-slate-700">
          {label}
          {required && <span className="text-brand-red ml-0.5">*</span>}
        </label>
      )}
      <input
        id={inputId}
        required={required}
        className={`w-full h-9 px-3 text-xs rounded-control border bg-white text-slate-900 placeholder:text-slate-400 transition-colors focus:outline-none focus:ring-2 focus:ring-brand-blue/15 ${
          error
            ? 'border-red-300 focus:border-brand-red'
            : 'border-brand-border hover:border-slate-300 focus:border-brand-blue'
        } ${className}`}
        {...rest}
      />
      {error && <p className="text-[11px] font-medium text-brand-red">{error}</p>}
      {!error && helperText && <p className="text-[11px] text-slate-500">{helperText}</p>}
    </div>
  );
};

export interface SearchInputProps {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  ariaLabel?: string;
  className?: string;
}

export const SearchInput: React.FC<SearchInputProps> = ({
  value,
  onChange,
  placeholder = 'Tìm kiếm...',
  ariaLabel,
  className = '',
}) => (
  <div className={`relative ${className}`}>
    <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
    <input
      type="text"
      value={value}
      aria-label={ariaLabel || placeholder}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      className="w-full h-9 pl-9 pr-8 text-xs rounded-control border border-brand-border bg-slate-50/70 text-slate-900 placeholder:text-slate-400 transition-colors hover:border-slate-300 focus:bg-white focus:outline-none focus:border-brand-blue focus:ring-2 focus:ring-brand-blue/15"
    />
    {value && (
      <button
        type="button"
        aria-label="Xóa từ khóa tìm kiếm"
        onClick={() => onChange('')}
        className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 p-0.5 rounded"
      >
        <X className="w-3.5 h-3.5" />
      </button>
    )}
  </div>
);

export interface SelectOptionItem {
  value: string;
  label: string;
}

export interface SelectProps extends React.SelectHTMLAttributes<HTMLSelectElement> {
  label?: string;
  options: SelectOptionItem[];
  error?: string;
}

export const Select: React.FC<SelectProps> = ({
  label,
  options,
  error,
  required,
  id,
  className = '',
  ...rest
}) => {
  const selectId = id || (label ? `select-${label.toLowerCase().replace(/\s+/g, '-')}` : undefined);
  return (
    <div className="space-y-1">
      {label && (
        <label htmlFor={selectId} className="block text-xs font-medium text-slate-700">
          {label}
          {required && <span className="text-brand-red ml-0.5">*</span>}
        </label>
      )}
      <select
        id={selectId}
        required={required}
        className={`h-9 px-3 text-xs rounded-control border bg-white text-slate-800 transition-colors focus:outline-none focus:ring-2 focus:ring-brand-blue/15 ${
          error
            ? 'border-red-300 focus:border-brand-red'
            : 'border-brand-border hover:border-slate-300 focus:border-brand-blue'
        } ${className}`}
        {...rest}
      >
        {options.map((opt) => (
          <option key={opt.value} value={opt.value}>
            {opt.label}
          </option>
        ))}
      </select>
      {error && <p className="text-[11px] font-medium text-brand-red">{error}</p>}
    </div>
  );
};

export interface ToggleProps {
  checked: boolean;
  onChange: (next: boolean) => void;
  label?: string;
  disabled?: boolean;
}

export const Toggle: React.FC<ToggleProps> = ({ checked, onChange, label, disabled = false }) => (
  <label
    className={`inline-flex items-center gap-2.5 select-none ${
      disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'
    }`}
  >
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => !disabled && onChange(!checked)}
      className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors ${
        checked ? 'bg-brand-blue' : 'bg-slate-300'
      }`}
    >
      <span
        className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow transition-transform ${
          checked ? 'translate-x-[18px]' : 'translate-x-[3px]'
        }`}
      />
    </button>
    {label && <span className="text-xs font-medium text-slate-700">{label}</span>}
  </label>
);
