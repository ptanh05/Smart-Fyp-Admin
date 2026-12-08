import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  HelpCircle,
  Info,
  MessageSquareText,
  X,
  XCircle,
} from 'lucide-react';
import { DIALOG_EVENT, type DialogRequest } from '../../utils/notify';
import './DialogHost.css';

/**
 * Hộp thoại xác nhận / nhập liệu có form chuẩn (thay cho window.alert/confirm/prompt).
 * Mount 1 lần tại App.tsx. Hỗ trợ Esc hủy, Tab/Shift+Tab giữ focus, Ctrl/Cmd+Enter gửi form.
 */
export const DialogHost: React.FC = () => {
  const [queue, setQueue] = useState<DialogRequest[]>([]);
  const [value, setValue] = useState('');
  const [touched, setTouched] = useState(false);

  const current = queue[0];
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handler = (e: Event) => {
      const req = (e as CustomEvent<DialogRequest>).detail;
      if (req) setQueue((q) => [...q, req]);
    };
    window.addEventListener(DIALOG_EVENT, handler);
    return () => window.removeEventListener(DIALOG_EVENT, handler);
  }, []);

  useEffect(() => {
    if (!current) return;
    setValue(current.defaultValue ?? '');
    setTouched(false);
    const prevFocus = document.activeElement as HTMLElement | null;
    const t = window.setTimeout(() => {
      if (current.kind === 'prompt') {
        inputRef.current?.focus();
      } else {
        confirmRef.current?.focus();
      }
    }, 0);
    return () => {
      window.clearTimeout(t);
      prevFocus?.focus?.();
    };
  }, [current]);

  const isPrompt = current?.kind === 'prompt';
  const isAlert = current?.kind === 'alert';
  const trimmed = value.trim();

  let validationError: string | null = null;
  if (isPrompt && current) {
    if (current.required && trimmed.length === 0) {
      validationError = 'Vui lòng nhập thông tin bắt buộc.';
    } else if (current.minLength && trimmed.length > 0 && trimmed.length < current.minLength) {
      validationError = `Vui lòng nhập tối thiểu ${current.minLength} ký tự.`;
    } else if (current.maxLength && value.length > current.maxLength) {
      validationError = `Nội dung vượt quá ${current.maxLength} ký tự.`;
    }
  }

  const canConfirm = !!current && (!isPrompt || !validationError);

  const close = (result: any) => {
    if (!current) return;
    current.resolve(result);
    setQueue((q) => q.slice(1));
  };

  const onCancel = () => close(isPrompt ? null : isAlert ? undefined : false);

  const onConfirm = () => {
    if (isPrompt) setTouched(true);
    if (!canConfirm) return;
    close(isPrompt ? trimmed : isAlert ? undefined : true);
  };

  const handlersRef = useRef({ onCancel, onConfirm, isPrompt });
  handlersRef.current = { onCancel, onConfirm, isPrompt };

  useEffect(() => {
    if (!current) return;

    const onKeyDown = (e: KeyboardEvent) => {
      const box = boxRef.current;
      if (!box) return;
      const target = e.target as HTMLElement | null;
      const { onCancel: cancel, onConfirm: confirm, isPrompt: promptMode } = handlersRef.current;

      if (e.key === 'Escape' || e.key === 'Esc') {
        e.preventDefault();
        e.stopImmediatePropagation();
        cancel();
        return;
      }

      if (e.key === 'Enter') {
        if (target?.tagName === 'BUTTON' && box.contains(target)) return;
        if (promptMode && target?.tagName === 'TEXTAREA' && box.contains(target)) {
          if (e.ctrlKey || e.metaKey) {
            e.preventDefault();
            confirm();
          }
          return;
        }
        e.preventDefault();
        return;
      }

      if (e.key === 'Tab') {
        const focusables = Array.from(
          box.querySelectorAll<HTMLElement>('button:not([disabled]), textarea')
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement as HTMLElement | null;
        const inside = !!active && box.contains(active) && active !== box;
        if (!inside) {
          e.preventDefault();
          (e.shiftKey ? last : first).focus();
        } else if (e.shiftKey && active === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && active === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };

    window.addEventListener('keydown', onKeyDown, true);
    return () => window.removeEventListener('keydown', onKeyDown, true);
  }, [current]);

  if (!current) return null;

  const badgeVariant =
    current.variant ||
    (current.danger ? 'danger' : isPrompt ? 'primary' : isAlert ? 'info' : 'primary');

  const title =
    current.title ??
    (isPrompt
      ? 'Nhập thông tin'
      : isAlert
      ? 'Thông báo'
      : current.danger
      ? 'Xác nhận thao tác'
      : 'Xác nhận');

  const renderBadgeIcon = () => {
    switch (badgeVariant) {
      case 'danger':
        return isAlert ? <XCircle size={20} /> : <AlertTriangle size={20} />;
      case 'warning':
        return <AlertTriangle size={20} />;
      case 'success':
        return <CheckCircle2 size={20} />;
      case 'info':
        return <Info size={20} />;
      case 'primary':
      default:
        return isPrompt ? <MessageSquareText size={20} /> : <HelpCircle size={20} />;
    }
  };

  const confirmBtnClass =
    badgeVariant === 'danger'
      ? 'utc-dialog-btn-danger'
      : badgeVariant === 'warning'
      ? 'utc-dialog-btn-warning'
      : 'utc-dialog-btn-primary';

  return (
    <div
      className="utc-dialog-overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onCancel();
      }}
    >
      <div
        ref={boxRef}
        tabIndex={-1}
        className="utc-dialog-card"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="utc-dialog-title"
        aria-describedby="utc-dialog-message"
      >
        <div className="utc-dialog-header">
          <div className="utc-dialog-title-group">
            <span className={`utc-dialog-icon-badge is-${badgeVariant}`} aria-hidden="true">
              {renderBadgeIcon()}
            </span>
            <h3 id="utc-dialog-title" className="utc-dialog-title">
              {title}
            </h3>
          </div>
          <button
            type="button"
            className="utc-dialog-close"
            onClick={onCancel}
            aria-label="Đóng hộp thoại"
          >
            <X size={18} />
          </button>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            onConfirm();
          }}
        >
          <div className="utc-dialog-body">
            <p id="utc-dialog-message" className="utc-dialog-message">
              {current.message}
            </p>

            {current.contextNote && (
              <div className="utc-dialog-context-note">{current.contextNote}</div>
            )}

            {isPrompt && (
              <div className="utc-dialog-field">
                <label className="utc-dialog-label" htmlFor="utc-dialog-input">
                  <span>
                    {current.label || 'Nội dung'}
                    {current.required && <span className="utc-dialog-required">*</span>}
                  </span>
                  {current.maxLength && (
                    <span className="utc-dialog-counter">
                      {value.length}/{current.maxLength}
                    </span>
                  )}
                </label>
                <textarea
                  id="utc-dialog-input"
                  ref={inputRef}
                  className={`utc-dialog-textarea ${touched && validationError ? 'has-error' : ''}`}
                  rows={3}
                  value={value}
                  placeholder={current.placeholder}
                  maxLength={current.maxLength}
                  onChange={(e) => {
                    setValue(e.target.value);
                    if (!touched) setTouched(true);
                  }}
                  onBlur={() => setTouched(true)}
                />
                {touched && validationError ? (
                  <span className="utc-dialog-field-error">{validationError}</span>
                ) : current.hint ? (
                  <span className="utc-dialog-hint">{current.hint}</span>
                ) : null}
              </div>
            )}
          </div>

          <div className="utc-dialog-actions">
            {!isAlert && (
              <button
                type="button"
                className="utc-dialog-btn utc-dialog-btn-cancel"
                onClick={onCancel}
              >
                {current.cancelText ?? 'Hủy'}
              </button>
            )}
            <button
              ref={confirmRef}
              type="submit"
              className={`utc-dialog-btn ${confirmBtnClass}`}
              disabled={isPrompt && touched && !canConfirm}
            >
              {current.confirmText ?? (isAlert ? 'Đã hiểu' : 'Xác nhận')}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export default DialogHost;
