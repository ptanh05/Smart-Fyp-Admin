import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from 'lucide-react';
import { TOAST_EVENT, type ToastEventDetail, type ToastType } from '../../utils/notify';
import './ToastHost.css';

interface ToastRecord extends ToastEventDetail {
  exiting?: boolean;
}

const MAX_TOASTS = 5;

const DEFAULT_TITLES: Record<ToastType, string> = {
  success: 'Thành công',
  error: 'Không thể thực hiện',
  warning: 'Lưu ý',
  info: 'Thông báo',
};

const cleanMessage = (message: string) =>
  (message || '').replace(/^([⚠️❌✅ℹ️🔔❗✓✕]+\s*)+/u, '').trim();

const renderIcon = (type: ToastType) => {
  switch (type) {
    case 'success':
      return <CheckCircle2 size={18} strokeWidth={2.2} />;
    case 'error':
      return <XCircle size={18} strokeWidth={2.2} />;
    case 'warning':
      return <AlertTriangle size={18} strokeWidth={2.2} />;
    case 'info':
    default:
      return <Info size={18} strokeWidth={2.2} />;
  }
};

interface ToastCardProps {
  toast: ToastRecord;
  onDismiss: (id: string) => void;
}

const ToastCard: React.FC<ToastCardProps> = ({ toast, onDismiss }) => {
  const [paused, setPaused] = useState(false);
  const timerRef = useRef<number | null>(null);
  const remainingRef = useRef<number>(toast.duration);
  const startedAtRef = useRef<number>(Date.now());

  const clearTimer = () => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  };

  useEffect(() => {
    if (toast.duration <= 0) return;
    if (paused) {
      remainingRef.current = Math.max(
        300,
        remainingRef.current - (Date.now() - startedAtRef.current)
      );
      clearTimer();
      return;
    }

    startedAtRef.current = Date.now();
    timerRef.current = window.setTimeout(() => {
      onDismiss(toast.id);
    }, remainingRef.current);

    return clearTimer;
  }, [paused, toast.duration, toast.id, onDismiss]);

  const role = toast.type === 'error' || toast.type === 'warning' ? 'alert' : 'status';

  return (
    <div
      className={`utc-toast-card is-${toast.type} ${toast.exiting ? 'is-exiting' : ''}`}
      role={role}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
    >
      <div className="utc-toast-icon-badge" aria-hidden="true">
        {renderIcon(toast.type)}
      </div>
      <div className="utc-toast-body">
        <div className="utc-toast-title">{toast.title || DEFAULT_TITLES[toast.type]}</div>
        <div className="utc-toast-message">{cleanMessage(toast.message)}</div>
      </div>
      <button
        type="button"
        className="utc-toast-close-btn"
        onClick={() => onDismiss(toast.id)}
        aria-label="Đóng thông báo"
        title="Đóng thông báo"
      >
        <X size={15} />
      </button>
      {toast.duration > 0 && (
        <div
          className="utc-toast-progress"
          style={{ animationDuration: `${toast.duration}ms` }}
          aria-hidden="true"
        />
      )}
    </div>
  );
};

export const ToastHost: React.FC = () => {
  const [toasts, setToasts] = useState<ToastRecord[]>([]);
  const exitTimersRef = useRef<Map<string, number>>(new Map());

  const dismiss = useCallback((id: string) => {
    setToasts((prev) =>
      prev.map((t) => (t.id === id ? { ...t, exiting: true } : t))
    );
    if (!exitTimersRef.current.has(id)) {
      const handle = window.setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
        exitTimersRef.current.delete(id);
      }, 200);
      exitTimersRef.current.set(id, handle);
    }
  }, []);

  useEffect(() => {
    const handler = (e: Event) => {
      const detail = (e as CustomEvent<ToastEventDetail>).detail;
      if (!detail || !detail.message) return;
      setToasts((prev) => [...prev.slice(-(MAX_TOASTS - 1)), detail]);
    };
    window.addEventListener(TOAST_EVENT, handler);
    return () => {
      window.removeEventListener(TOAST_EVENT, handler);
      exitTimersRef.current.forEach((timer) => window.clearTimeout(timer));
      exitTimersRef.current.clear();
    };
  }, []);

  if (toasts.length === 0) return null;

  return (
    <div className="utc-toast-host" aria-live="polite" aria-atomic="false">
      {toasts.map((toast) => (
        <ToastCard key={toast.id} toast={toast} onDismiss={dismiss} />
      ))}
    </div>
  );
};

export default ToastHost;
