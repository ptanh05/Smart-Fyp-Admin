import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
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
import { TopicApprovalPage } from '../pages/Topics/TopicApprovalPage';

const mockedGet = vi.mocked(apiClient.get);

describe('TopicApprovalPage outline PDF preview', () => {
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    URL.createObjectURL = vi.fn(() => 'blob:https://smart-fyp-admin.vercel.app/mock-outline-pdf');
    URL.revokeObjectURL = vi.fn();

    mockedGet.mockImplementation(async (url: string) => {
      if (url.startsWith('/admin/batches/')) {
        return {
          data: [{ id: 10, batch_code: 'DOT-TEST', batch_name: 'Đợt Test' }],
        } as any;
      }
      if (url.startsWith('/admin/projects/?')) {
        return {
          data: [
            {
              id: 176,
              student: 2,
              student_name: 'Trần Thị Bình',
              student_reg_no: '202600002',
              student_class: 'CNTT1',
              education_program: 'BACHELOR',
              supervisor: 1,
              supervisor_name: 'TS Nguyễn Văn A',
              topic_title_vi: 'Đề tài B',
              topic_title_en: '',
              topic_review_status: 'GV_CONFIRMED',
              topic_revision_notes: '',
              status: 'OUTLINE_PENDING',
              outline_file_url: 'https://smart-fyp-admin.onrender.com/media/outlines/sample.pdf',
            },
          ],
        } as any;
      }
      if (url === '/admin/projects/176/outline-file/') {
        return {
          data: new Blob(['%PDF-1.4 test'], { type: 'application/pdf' }),
          headers: {
            'content-type': 'application/pdf',
            'content-disposition': 'inline; filename="sample.pdf"',
          },
        } as any;
      }
      return { data: [] } as any;
    });
  });

  afterEach(() => {
    URL.createObjectURL = originalCreateObjectURL;
    URL.revokeObjectURL = originalRevokeObjectURL;
  });

  it('loads outline PDF via authenticated blob endpoint into same-origin blob iframe instead of cross-origin /media/ URL', async () => {
    render(
      <MemoryRouter>
        <TopicApprovalPage />
      </MemoryRouter>
    );

    const previewBtn = await screen.findByText(/Đề cương PDF \(Xem ngay\)/i);
    fireEvent.click(previewBtn);

    await waitFor(() => {
      expect(mockedGet).toHaveBeenCalledWith('/admin/projects/176/outline-file/', {
        responseType: 'blob',
      });
    });

    const iframe = await screen.findByTitle('Xem Đề Cương');
    expect(iframe.getAttribute('src')).toBe('blob:https://smart-fyp-admin.vercel.app/mock-outline-pdf');
    expect(iframe.getAttribute('src')).not.toContain('onrender.com');
  });

  it('displays clear Vietnamese error inside preview modal when outline file is missing on server (404)', async () => {
    mockedGet.mockImplementation(async (url: string) => {
      if (url.startsWith('/admin/batches/')) {
        return { data: [{ id: 10, batch_code: 'DOT-TEST', batch_name: 'Đợt Test' }] } as any;
      }
      if (url.startsWith('/admin/projects/?')) {
        return {
          data: [
            {
              id: 176,
              student: 2,
              student_name: 'Trần Thị Bình',
              student_reg_no: '202600002',
              student_class: 'CNTT1',
              education_program: 'BACHELOR',
              supervisor: 1,
              supervisor_name: 'TS Nguyễn Văn A',
              topic_title_vi: 'Đề tài B',
              topic_title_en: '',
              topic_review_status: 'GV_CONFIRMED',
              topic_revision_notes: '',
              status: 'OUTLINE_PENDING',
              outline_file_url: 'https://smart-fyp-admin.onrender.com/media/outlines/missing.pdf',
            },
          ],
        } as any;
      }
      if (url === '/admin/projects/176/outline-file/') {
        const errBlob = new Blob(
          [JSON.stringify({ detail: "Không tìm thấy tệp đề cương 'missing.pdf' trên hệ thống lưu trữ." })],
          { type: 'application/json' }
        );
        throw { response: { status: 404, data: errBlob } };
      }
      return { data: [] } as any;
    });

    render(
      <MemoryRouter>
        <TopicApprovalPage />
      </MemoryRouter>
    );

    const previewBtn = await screen.findByText(/Đề cương PDF \(Xem ngay\)/i);
    fireEvent.click(previewBtn);

    expect(await screen.findByText(/Không thể hiển thị tệp đề cương/i)).toBeTruthy();
    expect(await screen.findByText(/Không tìm thấy tệp đề cương 'missing.pdf'/i)).toBeTruthy();
  });
});
