import React from 'react';
import { Loader2 } from 'lucide-react';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'success' | 'ai';
export type ButtonSize = 'sm' | 'md' | 'lg';

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  isLoading?: boolean;
  fullWidth?: boolean;
  leftIcon?: React.ReactNode;
  rightIcon?: React.ReactNode;
}

const variantClasses: Record<ButtonVariant, string> = {
  primary:
    'bg-brand-blue text-white border border-brand-blue hover:bg-blue-700 hover:border-blue-700 shadow-xs',
  secondary:
    'bg-white text-slate-700 border border-brand-border hover:bg-slate-50 hover:border-slate-300 shadow-xs',
  ghost: 'bg-transparent text-slate-600 border border-transparent hover:bg-slate-100 hover:text-slate-900',
  danger:
    'bg-brand-red text-white border border-brand-red hover:bg-red-700 hover:border-red-700 shadow-xs',
  success:
    'bg-brand-green text-white border border-brand-green hover:bg-green-700 hover:border-green-700 shadow-xs',
  ai: 'bg-cyan-50 text-cyan-800 border border-cyan-200 hover:bg-cyan-100 hover:border-cyan-300',
};

const sizeClasses: Record<ButtonSize, string> = {
  sm: 'h-8 px-3 text-xs gap-1.5 rounded-lg',
  md: 'h-9 px-3.5 text-xs gap-2 rounded-control',
  lg: 'h-10 px-4 text-sm gap-2 rounded-control',
};

export const Button: React.FC<ButtonProps> = ({
  variant = 'primary',
  size = 'md',
  isLoading = false,
  fullWidth = false,
  leftIcon,
  rightIcon,
  className = '',
  disabled,
  children,
  type = 'button',
  ...rest
}) => {
  return (
    <button
      type={type}
      disabled={disabled || isLoading}
      className={`inline-flex items-center justify-center font-semibold transition-all duration-150 whitespace-nowrap select-none disabled:opacity-50 disabled:cursor-not-allowed ${variantClasses[variant]} ${sizeClasses[size]} ${fullWidth ? 'w-full' : ''} ${className}`}
      {...rest}
    >
      {isLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" /> : leftIcon}
      {children}
      {!isLoading && rightIcon}
    </button>
  );
};

export interface IconButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
  variant?: 'default' | 'ghost' | 'danger';
  size?: 'sm' | 'md';
}

export const IconButton: React.FC<IconButtonProps> = ({
  label,
  variant = 'default',
  size = 'md',
  className = '',
  type = 'button',
  children,
  ...rest
}) => {
  const styles = {
    default: 'bg-white border border-brand-border text-slate-600 hover:bg-slate-50 hover:text-slate-900',
    ghost: 'bg-transparent border border-transparent text-slate-500 hover:bg-slate-100 hover:text-slate-900',
    danger: 'bg-white border border-red-200 text-brand-red hover:bg-red-50',
  }[variant];

  const dims = size === 'sm' ? 'w-8 h-8 rounded-lg' : 'w-9 h-9 rounded-control';

  return (
    <button
      type={type}
      aria-label={label}
      title={label}
      className={`inline-flex items-center justify-center transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${styles} ${dims} ${className}`}
      {...rest}
    >
      {children}
    </button>
  );
};
