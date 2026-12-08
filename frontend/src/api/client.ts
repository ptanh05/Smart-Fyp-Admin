import axios from 'axios';

let rawBaseUrl = (import.meta.env.VITE_API_BASE_URL || (import.meta.env.PROD ? 'https://smart-fyp-admin.onrender.com/app' : 'http://localhost:8001/app')).trim();

if (rawBaseUrl.includes('smart-fyp-admin-backend.onrender.com')) {
  rawBaseUrl = rawBaseUrl.replace('smart-fyp-admin-backend.onrender.com', 'smart-fyp-admin.onrender.com');
}
if (rawBaseUrl.includes('smart-fyp-backend.onrender.com')) {
  rawBaseUrl = rawBaseUrl.replace('smart-fyp-backend.onrender.com', 'smart-fyp-admin.onrender.com');
}

export const API_BASE_URL = rawBaseUrl;

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  withCredentials: true,
  timeout: 60000, // 60s for Render free tier cold start
  headers: {
    'Content-Type': 'application/json',
  },
});

let memoryAccessToken: string | null = null;

export const setAccessToken = (token: string | null) => {
  memoryAccessToken = token;
  if (token) {
    apiClient.defaults.headers.common.Authorization = `Bearer ${token}`;
  } else {
    delete apiClient.defaults.headers.common.Authorization;
  }
};

export const getAccessToken = (): string | null => {
  return memoryAccessToken;
};

let isRefreshing = false;
let failedQueue: Array<{ resolve: (value: unknown) => void; reject: (reason?: any) => void }> = [];

const processQueue = (error: any, token: string | null = null) => {
  failedQueue.forEach((prom) => {
    if (error) {
      prom.reject(error);
    } else {
      prom.resolve(token);
    }
  });
  failedQueue = [];
};

apiClient.interceptors.request.use((config) => {
  const token = getAccessToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  // Khi gửi FormData, xóa Content-Type: application/json mặc định để trình duyệt
  // tự gắn multipart/form-data kèm boundary chính xác.
  if (typeof FormData !== 'undefined' && config.data instanceof FormData && config.headers) {
    const currentContentType =
      typeof config.headers.get === 'function'
        ? config.headers.get('Content-Type')
        : config.headers['Content-Type'];
    if (!currentContentType || String(currentContentType).includes('application/json')) {
      if (typeof config.headers.delete === 'function') {
        config.headers.delete('Content-Type');
      } else {
        delete config.headers['Content-Type'];
      }
    }
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config;

    if (error.response?.status === 401 && !originalRequest._retry) {
      if (originalRequest.url?.includes('/token/refresh/') || originalRequest.url?.includes('/login/')) {
        setAccessToken(null);
        return Promise.reject(error);
      }

      if (isRefreshing) {
        return new Promise((resolve, reject) => {
          failedQueue.push({ resolve, reject });
        })
          .then((token) => {
            originalRequest.headers.Authorization = `Bearer ${token}`;
            return apiClient(originalRequest);
          })
          .catch((err) => Promise.reject(err));
      }

      originalRequest._retry = true;
      isRefreshing = true;

      try {
        const response = await axios.post<{ access: string }>(
          `${API_BASE_URL}/token/refresh/`,
          {},
          { withCredentials: true }
        );
        const { access } = response.data;
        setAccessToken(access);
        apiClient.defaults.headers.common.Authorization = `Bearer ${access}`;
        originalRequest.headers.Authorization = `Bearer ${access}`;
        processQueue(null, access);
        return apiClient(originalRequest);
      } catch (refreshError: any) {
        const authErr = new Error('Phiên làm việc đã hết hạn. Vui lòng đăng nhập lại.');
        processQueue(authErr, null);
        setAccessToken(null);
        if (typeof window !== 'undefined' && !window.location.pathname.includes('/login')) {
          window.location.href = '/login';
        }
        return Promise.reject(authErr);
      } finally {
        isRefreshing = false;
      }
    }
    return Promise.reject(error);
  }
);

