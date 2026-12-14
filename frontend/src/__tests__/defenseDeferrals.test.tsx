import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../auth/AdminAuthContext', () => ({
  useAdminAuth: () => ({
    currentUser: { username: 'admin', full_name: 'Test Admin' },
    userType: 'admin',
    logout: vi.fn(),
  }),
  AdminAuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
  },
}));

import { apiClient } from '../api/client';
import { DefenseManagementPage } from '../pages/Defense/DefenseManagementPage';

const mockedGet = vi.mocked(apiClient.get);

describe('DefenseManagementPage deferral visibility', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();

    mockedGet.mockImplementation(async (url: string) => {
      if (url.startsWith('/admin/batches/')) {
        return {
          data: [
            {
              id: 10,
              batch_code: 'DOT-2',
              batch_name: 'Dot 2 nguoi',
              is_closed: false,
            },
          ],
        } as any;
      }
      if (url.startsWith('/admin/councils/')) {
        return {
          data: [
            {
              id: 1,
              council_name: 'Hội đồng 1',
              defense_room: 'P101',
              is_finalized: false,
            },
          ],
        } as any;
      }
      if (url.startsWith('/admin/projects/')) {
        return {
          data: [
            {
              id: 101,
              student: 1,
              student_name: 'Hà Lê Thị',
              student_reg_no: '221230800',
              student_class: 'CNTT1-K62',
              supervisor_name: 'TS Nguyễn Quang Trung',
              reviewer_name: 'PGS.TS Trần Thị Ngân',
              council: 1,
              council_name: 'Hội đồng 1',
              topic_title_vi: 'Đề tài A',
              status: 'DEFENSE_READY',
              supervisor_defense_confirmed: true,
              final_academic_eligibility: 'PENDING',
              deferral_status: 'REQUESTED',
              deferral_reason: '[Sức khỏe] Nhập viện điều trị dài ngày',
              supervisor_score: 9,
              reviewer_score: null,
              final_score_10: null,
              final_score_4: null,
              final_letter_grade: '',
              is_passed: false,
            },
            {
              id: 102,
              student: 2,
              student_name: 'Đỗ Thành Long',
              student_reg_no: '221230801',
              student_class: 'CNTT1-K62',
              supervisor_name: 'TS Nguyễn Quang Trung',
              reviewer_name: 'PGS.TS Nguyễn Văn Long',
              council: 1,
              council_name: 'Hội đồng 1',
              topic_title_vi: 'Đề tài B',
              status: 'DEFENSE_READY',
              supervisor_defense_confirmed: true,
              final_academic_eligibility: 'ELIGIBLE',
              deferral_status: 'NONE',
              deferral_reason: '',
              supervisor_score: 7,
              reviewer_score: null,
              final_score_10: null,
              final_score_4: null,
              final_letter_grade: '',
              is_passed: false,
            },
          ],
        } as any;
      }
      if (url.startsWith('/admin/deferrals/')) {
        return {
          data: [
            {
              id: 701,
              project: 101,
              student: 1,
              student_name: 'Hà Lê Thị',
              student_reg_no: '221230800',
              student_class: 'CNTT1-K62',
              topic_title_vi: 'Đề tài A',
              supervisor_defense_confirmed: true,
              final_academic_eligibility: 'PENDING',
              project_deferral_status: 'REQUESTED',
              reason: '[Sức khỏe] Nhập viện điều trị dài ngày',
              has_evidence_file: true,
              evidence_file_name: 'giay_xac_nhan_benh_vien.pdf',
              status: 'PENDING',
              submitted_at: '2026-12-14T04:00:00Z',
              supervisor_feedback: 'Đồng ý cho sinh viên bảo lưu.',
            },
            {
              // Orphan / filtered-out project that still has a formal deferral request
              id: 702,
              project: 999,
              student: 99,
              student_name: 'Nguyễn Văn Bảo',
              student_reg_no: '221230999',
              student_class: 'CNTT2-K62',
              topic_title_vi: 'Đề tài ngoài hội đồng',
              supervisor_defense_confirmed: false,
              final_academic_eligibility: 'INELIGIBLE',
              project_deferral_status: 'REQUESTED',
              reason: '[Học vụ] Chưa hoàn thành chứng chỉ ngoại ngữ',
              has_evidence_file: false,
              evidence_file_name: '',
              status: 'PENDING',
              submitted_at: '2026-12-14T05:00:00Z',
              supervisor_feedback: '',
            },
          ],
        } as any;
      }
      return { data: null } as any;
    });
  });

  it('shows pending deferral banner & inline badge on Tab 1 and merges all deferral requests on Tab 2', async () => {
    render(
      <MemoryRouter initialEntries={['/defense']}>
        <DefenseManagementPage />
      </MemoryRouter>
    );

    // Banner and alert count appear immediately on Tab 1
    await waitFor(() => {
      expect(
        screen.getByText(/Có 2 đơn xin bảo lưu đồ án đang chờ Khoa xét duyệt/)
      ).toBeInTheDocument();
    });
    expect(screen.getByText('2 chờ duyệt')).toBeInTheDocument();

    // Row for pending deferral student shows clickable pending deferral badge instead of "Chờ chấm"
    const inlinePendingBadge = screen.getByRole('button', { name: /Chờ duyệt bảo lưu/ });
    expect(inlinePendingBadge).toBeInTheDocument();

    // Click to jump directly to Tab 2
    fireEvent.click(inlinePendingBadge);

    await waitFor(() => {
      expect(
        screen.getByText(/Nhánh Bảo Lưu & Rà Soát Học Vụ Cuối/)
      ).toBeInTheDocument();
    });

    // Both the in-council student and the extra student from /admin/deferrals/ appear
    expect(screen.getByText('221230800')).toBeInTheDocument();
    expect(screen.getByText('221230999')).toBeInTheDocument();
    expect(screen.getByText('[Sức khỏe] Nhập viện điều trị dài ngày')).toBeInTheDocument();
    expect(screen.getByText('[Học vụ] Chưa hoàn thành chứng chỉ ngoại ngữ')).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /giay_xac_nhan_benh_vien\.pdf/ })
    ).toBeInTheDocument();
  });
});
