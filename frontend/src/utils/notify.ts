export type ToastType = 'success' | 'error' | 'warning' | 'info';

export interface ToastOptions {
  title?: string;
  duration?: number;
}

export interface ToastEventDetail {
  id: string;
  message: string;
  type: ToastType;
  title?: string;
  duration: number;
}

export const TOAST_EVENT = 'utc-admin:toast';
export const DIALOG_EVENT = 'utc-admin:dialog';

const DEFAULT_DURATIONS: Record<ToastType, number> = {
  success: 3800,
  info: 4200,
  warning: 5500,
  error: 6500,
};

const emitToast = (
  type: ToastType,
  message: string,
  options?: number | ToastOptions
) => {
  if (!message) return;
  const opts: ToastOptions =
    typeof options === 'number' ? { duration: options } : options || {};
  const duration = opts.duration ?? DEFAULT_DURATIONS[type];
  const detail: ToastEventDetail = {
    id: `toast-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`,
    message,
    type,
    title: opts.title,
    duration,
  };
  window.dispatchEvent(new CustomEvent<ToastEventDetail>(TOAST_EVENT, { detail }));
};

/**
 * Thông báo dạng Toast Card nổi (không chặn thao tác), mount qua <ToastHost />.
 */
export const notify = {
  success: (message: string, options?: number | ToastOptions) =>
    emitToast('success', message, options),
  error: (message: string, options?: number | ToastOptions) =>
    emitToast('error', message, options),
  warning: (message: string, options?: number | ToastOptions) =>
    emitToast('warning', message, options),
  info: (message: string, options?: number | ToastOptions) =>
    emitToast('info', message, options),
};

const STATUS_MESSAGES: Record<number, string> = {
  400: 'Dữ liệu gửi lên không hợp lệ.',
  401: 'Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại.',
  403: 'Bạn không có quyền thực hiện thao tác này.',
  404: 'Không tìm thấy dữ liệu yêu cầu.',
  409: 'Dữ liệu đã thay đổi hoặc không hợp lệ ở trạng thái hiện tại.',
  413: 'Tệp tin tải lên vượt quá dung lượng cho phép.',
  429: 'Bạn thao tác quá nhanh, vui lòng thử lại sau giây lát.',
  500: 'Máy chủ đang gặp sự cố, vui lòng thử lại sau.',
  502: 'Máy chủ tạm thời không phản hồi, vui lòng thử lại sau.',
  503: 'Hệ thống đang bảo trì, vui lòng thử lại sau.',
  504: 'Máy chủ phản hồi quá lâu, vui lòng thử lại sau.',
};

const firstString = (val: unknown): string | undefined => {
  if (typeof val === 'string' && val.trim()) return val.trim();
  if (Array.isArray(val)) {
    for (const item of val) {
      const s = firstString(item);
      if (s) return s;
    }
  }
  if (val && typeof val === 'object') {
    for (const v of Object.values(val as Record<string, unknown>)) {
      const s = firstString(v);
      if (s) return s;
    }
  }
  return undefined;
};

/**
 * Trích xuất thông điệp lỗi tiếng Việt rõ ràng từ lỗi Axios / DRF / Error.
 */
export const getErrorMessage = (
  err: any,
  fallback = 'Đã có lỗi xảy ra, vui lòng thử lại.'
): string => {
  if (!err) return fallback;
  if (typeof err === 'string') return err;
  if (typeof err.userMessage === 'string' && err.userMessage.trim()) {
    return err.userMessage.trim();
  }

  const data = err.response?.data;
  const status: number | undefined = err.response?.status;

  if (data && typeof data === 'object' && !(data instanceof Blob)) {
    const msg =
      firstString(data.detail) ||
      firstString(data.error) ||
      firstString(data.message) ||
      firstString(data.non_field_errors) ||
      firstString(data);
    if (msg && !msg.startsWith('<')) return msg;
  } else if (
    typeof data === 'string' &&
    data.trim() &&
    !data.trim().startsWith('<') &&
    data.length < 350
  ) {
    return data.trim();
  }

  if (status && STATUS_MESSAGES[status]) return STATUS_MESSAGES[status];
  if (status && status >= 500) return STATUS_MESSAGES[500];

  if (err.code === 'ECONNABORTED' || err.code === 'ETIMEDOUT') {
    return 'Kết nối quá thời gian chờ, vui lòng thử lại.';
  }
  if (
    err.message === 'Network Error' ||
    (typeof navigator !== 'undefined' && !navigator.onLine)
  ) {
    return 'Không thể kết nối tới máy chủ. Vui lòng kiểm tra kết nối mạng.';
  }
  if (typeof err.message === 'string' && err.message.trim() && !err.message.startsWith('Request failed with status code')) {
    return err.message.trim();
  }

  return fallback;
};

/**
 * Đọc lỗi JSON nằm trong Blob khi gọi API với responseType: 'blob'.
 */
export const getBlobErrorMessage = async (
  err: any,
  fallback = 'Không thể tải tệp tin. Vui lòng thử lại.'
): Promise<string> => {
  const blob = err?.response?.data;
  if (blob instanceof Blob) {
    try {
      const text = await blob.text();
      if (text && !text.trim().startsWith('<')) {
        try {
          const parsed = JSON.parse(text);
          const msg =
            firstString(parsed?.detail) ||
            firstString(parsed?.error) ||
            firstString(parsed?.message) ||
            firstString(parsed);
          if (msg) return msg;
        } catch {
          if (text.trim().length < 300) return text.trim();
        }
      }
    } catch {
      // Ignore blob decode failure and fall back to HTTP status handling
    }
  }
  return getErrorMessage(err, fallback);
};

export const notifyError = (context: string, err?: any) => {
  if (err === undefined) {
    notify.error(context);
    return;
  }
  notify.error(`${context}: ${getErrorMessage(err)}`);
};

export interface DialogOptions {
  title?: string;
  confirmText?: string;
  cancelText?: string;
  danger?: boolean;
  variant?: 'primary' | 'danger' | 'warning' | 'info' | 'success';
  /** Nội dung ngữ cảnh (tùy chọn) hiển thị trong khung thông tin phụ */
  contextNote?: string;
  /** Chỉ dùng cho promptDialog */
  label?: string;
  placeholder?: string;
  defaultValue?: string;
  required?: boolean;
  minLength?: number;
  maxLength?: number;
  hint?: string;
}

export interface DialogRequest extends DialogOptions {
  kind: 'confirm' | 'prompt' | 'alert';
  message: string;
  resolve: (value: any) => void;
}

const openDialog = <T,>(req: Omit<DialogRequest, 'resolve'>): Promise<T> =>
  new Promise<T>((resolve) => {
    window.dispatchEvent(
      new CustomEvent<DialogRequest>(DIALOG_EVENT, { detail: { ...req, resolve } })
    );
  });

/** Mở form xác nhận đẹp thay thế window.confirm. */
export const confirmDialog = (
  message: string,
  options: DialogOptions = {}
): Promise<boolean> => openDialog<boolean>({ kind: 'confirm', message, ...options });

/** Mở form nhập liệu có label + validation thay thế window.prompt. Trả về null khi hủy. */
export const promptDialog = (
  message: string,
  options: DialogOptions = {}
): Promise<string | null> => openDialog<string | null>({ kind: 'prompt', message, ...options });

/** Mở hộp thoại thông báo có cấu trúc thay thế window.alert cho thông tin quan trọng. */
export const alertDialog = (
  message: string,
  options: DialogOptions = {}
): Promise<void> => openDialog<void>({ kind: 'alert', message, ...options });
