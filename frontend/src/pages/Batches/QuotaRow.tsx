import React, { useEffect, useState } from 'react';
import { Check, Pencil, X, AlertTriangle } from 'lucide-react';
import { formatFullName } from '../../utils/nameHelper';

export interface QuotaItem {
  id: number;
  supervisor: number;
  supervisor_id_code: string;
  supervisor_name: string;
  academic_title: string;
  phone_number: string;
  batch: number;
  department: string;
  base_quota?: number;
  rank_multiplier?: number;
  viet_anh_quota: number;
  general_cntt_quota: number;
  max_total_quota: number;
  current_assigned: number;
}

interface Props {
  quota: QuotaItem;
  onSave: (quota: QuotaItem, maxTotal: number) => Promise<void>;
  readOnly?: boolean;
}

/**
 * Dòng cấu hình quota (chỉ tiêu hướng dẫn) của 1 giảng viên trong đợt.
 * Cho phép sửa nhanh "Max Quota" và lưu lại.
 */
export const QuotaRow: React.FC<Props> = ({ quota, onSave, readOnly = false }) => {
  const [editing, setEditing] = useState(false);
  const [maxTotal, setMaxTotal] = useState<number>(quota.max_total_quota ?? 0);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (readOnly && editing) {
      setEditing(false);
      setMaxTotal(quota.max_total_quota ?? 0);
      return;
    }
    if (!editing) {
      setMaxTotal(quota.max_total_quota ?? 0);
    }
  }, [quota.max_total_quota, editing, readOnly]);

  const assigned = quota.current_assigned || 0;
  const effectiveMax = editing ? maxTotal : (quota.max_total_quota ?? 0);
  const isOver = assigned > effectiveMax;

  const handleSave = async () => {
    const safeQuota = Number.isFinite(maxTotal) ? Math.max(0, Math.min(50, Math.trunc(maxTotal))) : 0;
    setSaving(true);
    try {
      await onSave(quota, safeQuota);
      setMaxTotal(safeQuota);
      setEditing(false);
    } catch {
      // Giữ trạng thái chỉnh sửa để người dùng điều chỉnh và lưu lại khi API lỗi
    } finally {
      setSaving(false);
    }
  };

  return (
    <tr>
      <td className="font-mono" style={{ fontSize: '0.82rem' }}>{quota.supervisor_id_code}</td>
      <td className="font-semibold">{formatFullName(quota.supervisor_name) || '—'}</td>
      <td>
        <span className="utc-badge-edu">{quota.academic_title || '—'}</span>
      </td>
      <td className="text-muted" style={{ fontSize: '0.84rem' }}>{quota.department || '—'}</td>
      <td>
        {editing ? (
          <input
            type="number"
            min={0}
            max={50}
            value={maxTotal}
            onChange={(e) => {
              const raw = e.target.value;
              if (raw === '') {
                setMaxTotal(0);
                return;
              }
              const parsed = Number(raw);
              if (Number.isFinite(parsed)) {
                setMaxTotal(Math.max(0, Math.min(50, Math.trunc(parsed))));
              }
            }}
            className="utc-input"
            style={{ width: '92px', padding: '0.35rem 0.55rem' }}
            autoFocus
          />
        ) : (
          <strong style={{ color: isOver ? '#b91c1c' : '#0f2b5c' }}>{quota.max_total_quota}</strong>
        )}
      </td>
      <td>
        <span
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '4px',
            fontWeight: 700,
            color: isOver ? '#b91c1c' : assigned > 0 ? '#0284c7' : '#94a3b8',
          }}
        >
          {assigned}
          {isOver && (
            <span title="Số SV đã phân công vượt quá chỉ tiêu" style={{ display: 'inline-flex' }}>
              <AlertTriangle size={14} color="#d97706" />
            </span>
          )}
        </span>
      </td>
      <td className="text-center">
        {editing ? (
          <div style={{ display: 'inline-flex', gap: '0.35rem' }}>
            <button
              type="button"
              className="utc-btn-emerald utc-btn-sm"
              onClick={handleSave}
              disabled={saving || readOnly}
            >
              {saving ? <span className="m-spinner" aria-hidden="true" /> : <Check size={14} />}
              <span>{saving ? 'Đang lưu...' : 'Lưu'}</span>
            </button>
            <button
              type="button"
              className="utc-btn-cancel utc-btn-sm"
              disabled={saving}
              onClick={() => {
                setMaxTotal(quota.max_total_quota ?? 0);
                setEditing(false);
              }}
              aria-label="Hủy chỉnh sửa quota"
            >
              <X size={14} />
            </button>
          </div>
        ) : (
          <button
            type="button"
            className="utc-btn-outline utc-btn-sm"
            disabled={readOnly}
            onClick={() => {
              setMaxTotal(quota.max_total_quota ?? 0);
              setEditing(true);
            }}
          >
            <Pencil size={13} />
            <span>Sửa quota</span>
          </button>
        )}
      </td>
    </tr>
  );
};

export default QuotaRow;
