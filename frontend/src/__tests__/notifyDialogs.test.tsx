import React from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, act, cleanup, waitFor } from '@testing-library/react';
import { DialogHost } from '../components/common/DialogHost';
import { ToastHost } from '../components/common/ToastHost';
import {
  alertDialog,
  confirmDialog,
  getBlobErrorMessage,
  notify,
  promptDialog,
} from '../utils/notify';
import { QuotaRow, type QuotaItem } from '../pages/Batches/QuotaRow';

afterEach(() => {
  cleanup();
});

const flush = () => act(async () => {
  await new Promise((r) => setTimeout(r, 10));
});

describe('Admin DialogHost & notify dialogs', () => {
  it('confirmDialog resolves true when confirmed and false when cancelled or Esc pressed', async () => {
    render(<DialogHost />);

    let res1: boolean | undefined;
    act(() => {
      confirmDialog('Xác nhận xóa đợt này?', {
        title: 'Xóa đợt ĐATN',
        confirmText: 'Xác nhận xóa',
        danger: true,
      }).then((v) => {
        res1 = v;
      });
    });

    const dialog = await screen.findByRole('alertdialog');
    expect(dialog).toBeInTheDocument();
    expect(screen.getByText('Xóa đợt ĐATN')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Xác nhận xóa' }));
    await waitFor(() => expect(res1).toBe(true));
    expect(screen.queryByRole('alertdialog')).toBeNull();

    let res2: boolean | undefined;
    act(() => {
      confirmDialog('Hủy bằng Esc?').then((v) => {
        res2 = v;
      });
    });

    await screen.findByRole('alertdialog');
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(res2).toBe(false));
  });

  it('promptDialog validates required & minLength and submits trimmed text via Ctrl+Enter', async () => {
    render(<DialogHost />);

    let result: string | null | undefined;
    act(() => {
      promptDialog('Nhập lý do loại sinh viên:', {
        title: 'Loại sinh viên',
        label: 'Lý do',
        contextNote: 'Hồ sơ sẽ chuyển sang DISQUALIFIED.',
        required: true,
        minLength: 4,
        confirmText: 'Lưu lý do',
      }).then((v) => {
        result = v;
      });
    });

    await screen.findByRole('alertdialog');
    expect(screen.getByText('Hồ sơ sẽ chuyển sang DISQUALIFIED.')).toBeInTheDocument();

    const textarea = screen.getByLabelText(/Lý do/i) as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'abc' } });
    fireEvent.blur(textarea);
    expect(screen.getByText(/tối thiểu 4 ký tự/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Lưu lý do' })).toBeDisabled();

    fireEvent.change(textarea, { target: { value: '  Nợ 12 tín chỉ  ' } });
    fireEvent.keyDown(textarea, { key: 'Enter', ctrlKey: true });
    await waitFor(() => expect(result).toBe('Nợ 12 tín chỉ'));
  });

  it('alertDialog shows single acknowledge button and resolves', async () => {
    render(<DialogHost />);

    let closed = false;
    act(() => {
      alertDialog('Hoàn tất đồng bộ dữ liệu.', { title: 'Thông tin' }).then(() => {
        closed = true;
      });
    });

    await screen.findByRole('alertdialog');
    expect(screen.queryByRole('button', { name: 'Hủy' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Đã hiểu' }));
    await waitFor(() => expect(closed).toBe(true));
  });
});

describe('Admin ToastHost & error helpers', () => {
  it('renders toast card, strips leading emoji, and closes on dismiss click', async () => {
    render(<ToastHost />);

    act(() => {
      notify.success('✓ Lưu cấu hình thành công!', { duration: 0 });
    });

    const statusEl = await screen.findByRole('status');
    expect(statusEl).toHaveTextContent('Lưu cấu hình thành công!');
    expect(statusEl.textContent).not.toContain('✓');

    fireEvent.click(screen.getByRole('button', { name: 'Đóng thông báo' }));
    await waitFor(() => expect(screen.queryByRole('status')).toBeNull());

    act(() => {
      notify.error('❌ Không thể kết nối.', { duration: 0 });
    });
    const alertEl = await screen.findByRole('alert');
    expect(alertEl).toHaveTextContent('Không thể kết nối.');
    expect(alertEl.textContent).not.toContain('❌');
  });

  it('getBlobErrorMessage extracts detail from Blob error payload', async () => {
    const blob = new Blob([JSON.stringify({ detail: 'Hội đồng chưa chốt điểm.' })], {
      type: 'application/json',
    });
    const msg = await getBlobErrorMessage({ response: { data: blob } }, 'Fallback');
    expect(msg).toBe('Hội đồng chưa chốt điểm.');
  });
});

describe('QuotaRow', () => {
  const sampleQuota: QuotaItem = {
    id: 11,
    supervisor: 101,
    supervisor_id_code: 'GV101',
    supervisor_name: 'Nguyen Van A',
    academic_title: 'PGS.TS',
    phone_number: '0901234567',
    batch: 5,
    department: 'Công nghệ phần mềm',
    viet_anh_quota: 4,
    general_cntt_quota: 6,
    max_total_quota: 10,
    current_assigned: 4,
  };

  it('edits quota, clamps values to [0..50], and calls onSave cleanly', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(
      <table>
        <tbody>
          <QuotaRow quota={sampleQuota} onSave={onSave} />
        </tbody>
      </table>
    );

    fireEvent.click(screen.getByRole('button', { name: /Sửa quota/i }));
    const input = screen.getByRole('spinbutton') as HTMLInputElement;
    fireEvent.change(input, { target: { value: '99' } });
    expect(input.value).toBe('50');

    fireEvent.click(screen.getByRole('button', { name: /Lưu/i }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith(sampleQuota, 50));
    expect(screen.queryByRole('spinbutton')).toBeNull();
  });

  it('stays in edit mode if onSave rejects and disables edit when readOnly', async () => {
    const onSave = vi.fn().mockRejectedValue(new Error('Network fail'));
    const { rerender } = render(
      <table>
        <tbody>
          <QuotaRow quota={sampleQuota} onSave={onSave} />
        </tbody>
      </table>
    );

    fireEvent.click(screen.getByRole('button', { name: /Sửa quota/i }));
    fireEvent.click(screen.getByRole('button', { name: /Lưu/i }));

    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    expect(screen.getByRole('spinbutton')).toBeInTheDocument();

    rerender(
      <table>
        <tbody>
          <QuotaRow quota={sampleQuota} onSave={onSave} readOnly />
        </tbody>
      </table>
    );
    expect(screen.queryByRole('spinbutton')).toBeNull();
    expect(screen.getByRole('button', { name: /Sửa quota/i })).toBeDisabled();
  });
});
