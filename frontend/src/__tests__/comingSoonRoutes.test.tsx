import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../auth/AdminAuthContext', () => ({
  useAdminAuth: () => ({
    isAuthenticated: true,
    loading: false,
    userType: 'admin',
    currentUser: { username: 'admin', full_name: 'Admin UTC' },
    logout: vi.fn(),
  }),
  AdminAuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock('../api/features', () => ({
  featuresApi: {
    getFacultyAnalytics: vi.fn().mockResolvedValue({
      summary: { total_projects: 0, passed: 0, failed: 0, deferred: 0, pass_rate: 0, avg_score_10: 0 },
      status_breakdown: {},
      grade_distribution: {},
      supervisor_load: [],
    }),
    getScoreDiscrepancy: vi.fn().mockResolvedValue([]),
  },
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn().mockResolvedValue({ data: [] }),
    post: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
  },
}));

import { AppRoutes } from '../App';

const TARGET_COMING_SOON_ROUTES = [
  { path: '/feature-audit-logs', label: 'Nhật Ký Hành Động' },
  { path: '/data-retention', label: 'Lưu Giữ Dữ Liệu' },
  { path: '/archive', label: 'Kho Lưu Trữ Đồ Án' },
  { path: '/rubrics', label: 'Quản Lý Rubric' },
  { path: '/appeals', label: 'Phúc Khảo / Bảo Vệ Lại' },
];

describe('Coming Soon routes in SmartFYP Admin', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it.each(TARGET_COMING_SOON_ROUTES)(
    'renders unified Coming Soon card inside AdminLayout for $path ($label)',
    async ({ path, label }) => {
      render(
        <MemoryRouter initialEntries={[path]}>
          <AppRoutes />
        </MemoryRouter>
      );

      expect(await screen.findByText('COMING SOON')).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Tính năng đang được phát triển' })).toBeInTheDocument();
      expect(
        screen.getByText('Nhà phát triển đang hoàn thiện tính năng này. Vui lòng quay lại sau!')
      ).toBeInTheDocument();

      // Sidebar & Header remain intact
      expect(screen.getByText('Hệ Thống Quản Trị Dữ Liệu Đồ Án Tốt Nghiệp UTC')).toBeInTheDocument();
      expect(screen.getAllByText(label).length).toBeGreaterThanOrEqual(2); // Sidebar nav + Coming Soon card
    }
  );

  it('does not affect other routes such as /analytics', async () => {
    render(
      <MemoryRouter initialEntries={['/analytics']}>
        <AppRoutes />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.queryByText('COMING SOON')).not.toBeInTheDocument();
      expect(screen.queryByText('Tính năng đang được phát triển')).not.toBeInTheDocument();
    });
  });
});
