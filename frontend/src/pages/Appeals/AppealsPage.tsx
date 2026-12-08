import React, { useState, useEffect } from 'react';
import { AdminLayout } from '../../components/layout/AdminLayout';
import { apiClient } from '../../api/client';
import { notify } from '../../utils/notify';
import './AppealsPage.css';

interface Appeal {
  id: number;
  appeal_type: string;
  appeal_type_label: string;
  status: string;
  status_label: string;
  reason: string;
  decision_note: string;
  created_at: string | null;
  decided_at: string | null;
  student_name: string;
  student_mssv: string;
  project_id: number | null;
  project_title: string;
  council_name: string;
  decided_by_name: string;
}

export const AppealsPage: React.FC = () => {
  const [appeals, setAppeals] = useState<Appeal[]>([]);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [batches, setBatches] = useState<any[]>([]);
  const [batchFilter, setBatchFilter] = useState<string>('');

  // Decide modal
  const [showDecideModal, setShowDecideModal] = useState(false);
  const [targetAppeal, setTargetAppeal] = useState<Appeal | null>(null);
  const [decision, setDecision] = useState<'APPROVED' | 'REJECTED'>('APPROVED');
  const [decisionNote, setDecisionNote] = useState('');
  const [deciding, setDeciding] = useState(false);
  const [decideError, setDecideError] = useState<string | null>(null);

  const fetchAppeals = async () => {
    try {
      setLoading(true);
      const params = new URLSearchParams();
      if (statusFilter) params.set('status', statusFilter);
      if (batchFilter) params.set('batch_id', batchFilter);
      const res = await apiClient.get(`/admin/appeals/?${params.toString()}`);
      setAppeals(Array.isArray(res.data) ? res.data : []);
    } catch (err) {
      console.error(err);
      setAppeals([]);
    } finally {
      setLoading(false);
    }
  };

  const fetchBatches = async () => {
    try {
      const res = await apiClient.get('/admin/batches/');
      const list = Array.isArray(res.data) ? res.data : (res.data?.results || []);
      setBatches(list);
    } catch {
      setBatches([]);
    }
  };

  useEffect(() => {
    fetchBatches();
  }, []);

  useEffect(() => {
    fetchAppeals();
  }, [statusFilter, batchFilter]);

  const handleOpenDecide = (appeal: Appeal, initialDecision: 'APPROVED' | 'REJECTED') => {
    setTargetAppeal(appeal);
    setDecision(initialDecision);
    setDecisionNote('');
    setDecideError(null);
    setShowDecideModal(true);
  };

  const handleDecide = async () => {
    if (!targetAppeal) return;
    if (decision === 'REJECTED' && !decisionNote.trim()) {
      setDecideError('Vui lòng nhập lý do từ chối đơn phúc khảo.');
      return;
    }
    setDeciding(true);
    setDecideError(null);
    try {
      const res = await apiClient.post(`/admin/appeals/${targetAppeal.id}/decide/`, {
        decision,
        note: decisionNote.trim(),
      });
      setShowDecideModal(false);
      notify.success(res.data?.message || (decision === 'APPROVED' ? 'Đã phê duyệt đơn phúc khảo.' : 'Đã từ chối đơn phúc khảo.'));
      fetchAppeals();
    } catch (err: any) {
      setDecideError(err.response?.data?.detail || err.message);
    } finally {
      setDeciding(false);
    }
  };

  const statusBadge = (s: string) => {
    const map: Record<string, { bg: string; color: string }> = {
      PENDING: { bg: '#fff3cd', color: '#856404' },
      APPROVED: { bg: '#d4edda', color: '#155724' },
      REJECTED: { bg: '#f8d7da', color: '#721c24' },
    };
    const style = map[s] || { bg: '#e2e8f0', color: '#333' };
    return (
      <span style={{
        background: style.bg, color: style.color,
        padding: '2px 10px', borderRadius: 20, fontSize: 12, fontWeight: 600,
      }}>
        {s === 'PENDING' ? 'Chờ xử lý' : s === 'APPROVED' ? 'Chấp thuận' : 'Từ chối'}
      </span>
    );
  };

  const typeBadge = (t: string) => (
    <span style={{
      background: t === 'RE_DEFENSE' ? '#cce5ff' : '#e2e3e5',
      color: t === 'RE_DEFENSE' ? '#004085' : '#495057',
      padding: '2px 10px', borderRadius: 20, fontSize: 12, fontWeight: 600,
    }}>
      {t === 'RE_DEFENSE' ? 'Bảo vệ lại' : 'Phúc khảo điểm'}
    </span>
  );

  return (
    <AdminLayout>
      <div className="utc-admin-portal utc-appeals-portal">
        <div style={{ marginBottom: 24 }}>
          <h2 style={{ margin: 0, fontSize: 22, fontWeight: 700, color: '#1e293b' }}>
            📋 Phúc khảo / Bảo vệ lại
          </h2>
          <p style={{ margin: '4px 0 0', color: '#64748b', fontSize: 14 }}>
            Danh sách đơn phúc khảo điểm và xin bảo vệ lại của sinh viên.
          </p>
        </div>

        {/* Filters */}
        <div style={{ display: 'flex', gap: 12, marginBottom: 20, flexWrap: 'wrap' }}>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            style={{ padding: '8px 12px', borderRadius: 6, border: '1px solid #cbd5e1', fontSize: 14 }}
          >
            <option value="">Tất cả trạng thái</option>
            <option value="PENDING">Chờ xử lý</option>
            <option value="APPROVED">Chấp thuận</option>
            <option value="REJECTED">Từ chối</option>
          </select>
          <select
            value={batchFilter}
            onChange={(e) => setBatchFilter(e.target.value)}
            style={{ padding: '8px 12px', borderRadius: 6, border: '1px solid #cbd5e1', fontSize: 14 }}
          >
            <option value="">Tất cả đợt</option>
            {batches.map((b) => (
              <option key={b.id} value={b.id}>{b.batch_code} - {b.batch_name}</option>
            ))}
          </select>
          <button
            onClick={fetchAppeals}
            style={{ padding: '8px 16px', borderRadius: 6, border: 'none', background: '#003366', color: '#fff', fontSize: 14, cursor: 'pointer' }}
          >
            🔄 Làm mới
          </button>
        </div>

        {loading ? (
          <p style={{ color: '#64748b' }}>Đang tải...</p>
        ) : appeals.length === 0 ? (
          <div style={{ textAlign: 'center', padding: 48, color: '#94a3b8' }}>
            <div style={{ fontSize: 48, marginBottom: 12 }}>📭</div>
            <p>Không có đơn phúc khảo nào.</p>
          </div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
              <thead>
                <tr style={{ background: '#f8fafc', borderBottom: '2px solid #e2e8f0' }}>
                  <th style={thStyle}>ID</th>
                  <th style={thStyle}>Sinh viên / MSSV</th>
                  <th style={thStyle}>Đề tài</th>
                  <th style={thStyle}>Hội đồng</th>
                  <th style={thStyle}>Loại</th>
                  <th style={thStyle}>Trạng thái</th>
                  <th style={thStyle}>Lý do</th>
                  <th style={thStyle}>Ngày tạo</th>
                  <th style={thStyle}>Thao tác</th>
                </tr>
              </thead>
              <tbody>
                {appeals.map((appeal) => (
                  <tr key={appeal.id} style={{ borderBottom: '1px solid #f1f5f9' }}>
                    <td style={tdStyle}>#{appeal.id}</td>
                    <td style={tdStyle}>
                      <div style={{ fontWeight: 600 }}>{appeal.student_name}</div>
                      <div style={{ color: '#64748b', fontSize: 12 }}>{appeal.student_mssv}</div>
                    </td>
                    <td style={{ ...tdStyle, maxWidth: 200 }}>
                      <div style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={appeal.project_title}>
                        {appeal.project_title || '—'}
                      </div>
                    </td>
                    <td style={tdStyle}>{appeal.council_name || '—'}</td>
                    <td style={tdStyle}>{typeBadge(appeal.appeal_type)}</td>
                    <td style={tdStyle}>{statusBadge(appeal.status)}</td>
                    <td style={{ ...tdStyle, maxWidth: 180 }}>
                      <div style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={appeal.reason}>
                        {appeal.reason}
                      </div>
                      {appeal.decision_note && (
                        <div style={{ color: '#64748b', fontSize: 11 }} title={appeal.decision_note}>
                          GHI CHÚ: {appeal.decision_note}
                        </div>
                      )}
                    </td>
                    <td style={tdStyle}>{appeal.created_at ? new Date(appeal.created_at).toLocaleDateString('vi-VN') : '—'}</td>
                    <td style={tdStyle}>
                      {appeal.status === 'PENDING' && (
                        <div style={{ display: 'flex', gap: 6 }}>
                          <button
                            onClick={() => handleOpenDecide(appeal, 'APPROVED')}
                            style={{ padding: '4px 10px', borderRadius: 4, border: 'none', background: '#198754', color: '#fff', fontSize: 12, cursor: 'pointer' }}
                          >
                            ✅ Duyệt
                          </button>
                          <button
                            onClick={() => handleOpenDecide(appeal, 'REJECTED')}
                            style={{ padding: '4px 10px', borderRadius: 4, border: 'none', background: '#dc3545', color: '#fff', fontSize: 12, cursor: 'pointer' }}
                          >
                            ❌ Từ chối
                          </button>
                        </div>
                      )}
                      {appeal.status !== 'PENDING' && (
                        <span style={{ color: '#64748b', fontSize: 12 }}>
                          {appeal.decided_by_name} • {appeal.decided_at ? new Date(appeal.decided_at).toLocaleDateString('vi-VN') : ''}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Decide Modal */}
        {showDecideModal && targetAppeal && (
          <div className="utc-appeals-modal-backdrop">
            <div className="utc-appeals-modal-card">
              <h3 style={{ margin: '0 0 12px', color: decision === 'APPROVED' ? '#155724' : '#721c24' }}>
                {decision === 'APPROVED' ? '✅ Chấp thuận đơn' : '❌ Từ chối đơn'} #{targetAppeal.id}
              </h3>

              <div style={{ background: '#f8fafc', borderRadius: 6, padding: 12, marginBottom: 12, fontSize: 13 }}>
                <div><strong>Sinh viên:</strong> {targetAppeal.student_name} ({targetAppeal.student_mssv})</div>
                <div><strong>Loại:</strong> {targetAppeal.appeal_type_label}</div>
                <div><strong>Lý do:</strong> {targetAppeal.reason}</div>
              </div>

              {decision === 'APPROVED' && targetAppeal.appeal_type === 'RE_DEFENSE' && (
                <div style={{ background: '#f8d7da', border: '1px solid #f5c6cb', borderRadius: 6, padding: 12, marginBottom: 12 }}>
                  <strong>⚠️ Cảnh báo quan trọng:</strong>
                  <div style={{ margin: '4px 0 0', fontSize: 13 }}>
                    Việc chấp thuận <strong>Bảo vệ lại</strong> sẽ:
                    <ul style={{ margin: '4px 0 0', paddingLeft: 20 }}>
                      <li>Xóa toàn bộ điểm chấm Hội đồng (CouncilLiveScore) của đề tài</li>
                      <li>Xóa chữ ký biên bản bảo vệ</li>
                      <li>Reset điểm tổng kết và trạng thái về <strong>DEFENSE_READY</strong></li>
                    </ul>
                    Hành động này <strong>không thể hoàn tác</strong>.
                  </div>
                </div>
              )}

              <label style={{ display: 'block', marginBottom: 6, fontWeight: 600 }}>
                Ghi chú quyết định:
              </label>
              <textarea
                value={decisionNote}
                onChange={(e) => setDecisionNote(e.target.value)}
                rows={3}
                placeholder="Nhập ghi chú (tùy chọn)..."
                style={{ width: '100%', boxSizing: 'border-box', borderRadius: 6, border: '1px solid #cbd5e1', padding: 8, fontSize: 14, resize: 'vertical' }}
              />

              {decideError && (
                <p style={{ color: '#dc3545', fontSize: 13, marginTop: 8 }}>{decideError}</p>
              )}

              <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end', marginTop: 16 }}>
                <button
                  onClick={() => setShowDecideModal(false)}
                  disabled={deciding}
                  style={{ padding: '8px 16px', borderRadius: 6, border: '1px solid #cbd5e1', background: '#fff', cursor: 'pointer' }}
                >
                  Hủy
                </button>
                <button
                  onClick={handleDecide}
                  disabled={deciding}
                  style={{
                    padding: '8px 16px', borderRadius: 6, border: 'none',
                    background: decision === 'APPROVED' ? '#198754' : '#dc3545',
                    color: '#fff', cursor: 'pointer', fontWeight: 600,
                  }}
                >
                  {deciding ? 'Đang xử lý...' : (decision === 'APPROVED' ? '✅ Xác nhận Duyệt' : '❌ Xác nhận Từ chối')}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </AdminLayout>
  );
};

const thStyle: React.CSSProperties = {
  padding: '10px 12px', textAlign: 'left', fontWeight: 600,
  color: '#475569', fontSize: 13, whiteSpace: 'nowrap',
};
const tdStyle: React.CSSProperties = {
  padding: '10px 12px', verticalAlign: 'top',
};
