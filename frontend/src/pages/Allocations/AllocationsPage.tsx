import React, { useState, useEffect } from 'react';
import { AdminLayout } from '../../components/layout/AdminLayout';
import { apiClient } from '../../api/client';
import { formatFullName } from '../../utils/nameHelper';
import { notify, notifyError, confirmDialog } from '../../utils/notify';
import './AllocationsPage.css';

interface SupervisorQuota {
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

interface ProjectAdmin {
  id: number | string;
  student: number | null;
  student_name: string;
  student_reg_no: string;
  student_class: string;
  education_program?: string;
  supervisor: number | null;
  supervisor_name: string;
  topic_title_vi: string;
  status: string;
  topic_review_status?: string;
  is_unassigned?: boolean;
  preference_1_name?: string;
  preference_2_name?: string;
  preference_3_name?: string;
}

export const AllocationsPage: React.FC = () => {
  const [batches, setBatches] = useState<any[]>([]);
  const [selectedBatchId, setSelectedBatchId] = useState<number | null>(null);
  const [quotas, setQuotas] = useState<SupervisorQuota[]>([]);
  const [projects, setProjects] = useState<ProjectAdmin[]>([]);
  const [loading, setLoading] = useState(true);
  const [matching, setMatching] = useState(false);
  const [matchResult, setMatchResult] = useState<any>(null);
  const [sendingEmails, setSendingEmails] = useState(false);

  // Manual Override Modal
  const [showOverrideModal, setShowOverrideModal] = useState(false);
  const [overrideStudent, setOverrideStudent] = useState<ProjectAdmin | null>(null);
  const [selectedSupervisorId, setSelectedSupervisorId] = useState<number | ''>('');
  const [togglingSupplementary, setTogglingSupplementary] = useState(false);

  const fetchBatches = async () => {
    try {
      const res = await apiClient.get(`/admin/batches/?_t=${Date.now()}`);
      const list = Array.isArray(res.data) ? res.data : (res.data?.results || []);
      setBatches(list);
      if (list.length > 0 && !selectedBatchId) {
        const savedId = localStorage.getItem('utc_selected_batch_id');
        const found = savedId ? list.find((b: any) => b.id === Number(savedId)) : null;
        if (found) {
          setSelectedBatchId(found.id);
        } else {
          const preferredBatch =
            list.find((b: any) => b.is_active && b.batch_code.includes('K62')) ||
            list.find((b: any) => b.is_active) ||
             list[0];
          setSelectedBatchId(preferredBatch.id);
        }
      } else if (list.length === 0) {
        setLoading(false);
      }
    } catch (err) {
      console.error(err);
      setBatches([]);
      setLoading(false);
    }
  };

  const fetchData = async () => {
    if (!selectedBatchId) return;
    try {
      setLoading(true);
      const [quotaRes, projRes] = await Promise.all([
        apiClient.get(`/admin/quotas/?batch_id=${selectedBatchId}`),
        apiClient.get(`/admin/projects/?batch_id=${selectedBatchId}`),
      ]);
      setQuotas(Array.isArray(quotaRes.data) ? quotaRes.data : (quotaRes.data?.results || []));
      setProjects(Array.isArray(projRes.data) ? projRes.data : (projRes.data?.results || []));
    } catch (err) {
      console.error(err);
      setQuotas([]);
      setProjects([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchBatches();
  }, []);

  useEffect(() => {
    if (selectedBatchId) {
      fetchData();
    }
  }, [selectedBatchId]);

  const currentBatch = batches.find((b) => b.id === selectedBatchId);
  const isSupplementaryOpen = Boolean(currentBatch?.supplementary_open);
  const isAllocationLocked = currentBatch?.current_stage === 'PHASE_2_LOCKED';
  const isAllocationPublished = Boolean(
    currentBatch?.is_allocation_published ||
    (currentBatch?.current_stage && !['PHASE_1_SETUP', 'PHASE_2_ALLOCATING', 'PHASE_2_LOCKED'].includes(currentBatch.current_stage))
  );
  const canToggleSupplementary = Boolean(
    currentBatch &&
    !currentBatch.is_closed &&
    !['PHASE_1_SETUP', 'PHASE_5_IN_PROGRESS', 'PHASE_6_DEFENSE', 'COMPLETED'].includes(currentBatch.current_stage)
  );

  const totalQuota = quotas.reduce((s, q) => s + (q.max_total_quota || 0), 0);
  const studentProjects = projects.filter((p) => p.student);
  const totalAssigned = studentProjects.filter((p) => p.supervisor).length;
  const unassignedCount = studentProjects.filter((p) => !p.supervisor).length;

  const handleRunMCMF = async () => {
    if (!selectedBatchId) return;
    const isEngineer = currentBatch?.program_type === 'ENGINEER';
    const confirmMsg = isEngineer
      ? 'Chạy tối ưu phân công tự động (MCMF Matching)?\nLưu ý: Hệ Kỹ sư sẽ kích hoạt ràng buộc cứng: chỉ phân công GVHD có học vị Tiến sĩ (TS) trở lên.'
      : 'Bạn có chắc chắn muốn chạy thuật toán phân GVHD tự động (MCMF Matching tối ưu NV1-NV3)?';

    const ok = await confirmDialog(confirmMsg, {
      title: 'Phân công tự động (MCMF Matching)',
      confirmText: 'Chạy phân công',
    });
    if (!ok) return;

    try {
      setMatching(true);
      setMatchResult(null);
      const res = await apiClient.post('/admin/allocations/auto-match/', {
        batch_id: selectedBatchId,
      });
      setMatchResult(res.data);
      await fetchBatches();
      await fetchData();
      if (res.data?.unassigned_count === 0) {
        notify.success(
          `Chạy giải thuật MCMF thành công: Đã ghép đủ 100% (${res.data.matched_count} sinh viên)! Sẵn sàng Chốt & Công bố.`
        );
      } else {
        notify.info(
          `Chạy MCMF: Đã ghép ${res.data?.matched_count || 0} SV. Còn ${res.data?.unassigned_count || 0} SV cần phân công thủ công.`
        );
      }
    } catch (err: any) {
      notifyError('Lỗi chạy MCMF', err);
    } finally {
      setMatching(false);
    }
  };

  const handleFinalizeAllocation = async () => {
    if (!selectedBatchId || isAllocationLocked || isAllocationPublished) return;

    if (unassignedCount > 0) {
      notify.error(
        `Vẫn còn ${unassignedCount} sinh viên chưa được phân công GVHD. Vui lòng hoàn tất phân công trước khi chốt!`
      );
      return;
    }

    const ok = await confirmDialog(
      'Khoa xác nhận CHỐT phân công đợt đồ án này? Sau khi chốt, đề xuất sẽ được khóa để chuẩn bị công bố.',
      {
        title: 'Chốt phân công GVHD',
        confirmText: 'Xác nhận chốt',
      }
    );
    if (!ok) return;

    try {
      const res = await apiClient.post('/admin/allocations/finalize/', { batch_id: selectedBatchId });
      notify.success(res.data?.message || 'Đã chốt phân công thành công! Bạn có thể nhấn Công Bố & Gửi Thông Báo.');
      await fetchBatches();
      await fetchData();
    } catch (err: any) {
      notifyError('Lỗi chốt phân công', err);
    }
  };

  const handlePublishAllocation = async () => {
    if (!selectedBatchId || sendingEmails || matching || loading) return;

    if (isAllocationPublished) {
      notify.info('Đợt này đã được công bố kết quả phân công trước đó.');
      return;
    }

    if (unassignedCount > 0) {
      notify.error(
        `Vẫn còn ${unassignedCount} sinh viên chưa được phân công GVHD. Vui lòng hoàn tất phân công trước khi công bố!`
      );
      return;
    }

    // Nếu chưa chốt phân công (đang ở giai đoạn phân công): Tự động hỗ trợ Chốt và Công bố liền mạch
    if (!isAllocationLocked) {
      const confirmAll = await confirmDialog(
        'Đợt này chưa được chốt danh sách. Bạn có xác nhận muốn CHỐT PHÂN CÔNG và CÔNG BỐ KẾT QUẢ (gửi thông báo cho toàn bộ Giảng viên & Sinh viên) ngay bây giờ?',
        {
          title: 'Chốt & Công bố phân công',
          confirmText: 'Chốt & Công bố',
        }
      );
      if (!confirmAll) return;

      try {
        setSendingEmails(true);
        // Bước 1: Gọi chốt phân công
        const finalizeRes = await apiClient.post('/admin/allocations/finalize/', { batch_id: selectedBatchId });
        if (finalizeRes.data && finalizeRes.data.success === false) {
          notify.error(finalizeRes.data.error || 'Lỗi khi chốt phân công');
          return;
        }

        // Bước 2: Gọi công bố và phát thông báo
        const pubRes = await apiClient.post('/admin/allocations/publish/', { batch_id: selectedBatchId });
        notify.success(
          pubRes.data?.message || 'Đã chốt, công bố và gửi thông báo thành công! Chuyển sang Giai đoạn 3.'
        );
        await fetchBatches();
        await fetchData();
      } catch (err: any) {
        notifyError('Lỗi công bố phân công', err);
      } finally {
        setSendingEmails(false);
      }
      return;
    }

    // Nếu đã chốt phân công rồi (PHASE_2_LOCKED)
    const confirmPub = await confirmDialog(
      'CÔNG BỐ & PHÁT THÔNG BÁO kết quả phân công cho toàn bộ Giảng viên và Sinh viên qua hệ thống?',
      {
        title: 'Công bố kết quả phân công',
        confirmText: 'Công bố & gửi thông báo',
      }
    );
    if (!confirmPub) return;

    try {
      setSendingEmails(true);
      const res = await apiClient.post('/admin/allocations/publish/', { batch_id: selectedBatchId });
      notify.success(res.data?.message || 'Đã công bố và gửi thông báo thành công! Chuyển sang Giai đoạn 3.');
      await fetchBatches();
      await fetchData();
    } catch (err: any) {
      notifyError('Lỗi công bố phân công', err);
    } finally {
      setSendingEmails(false);
    }
  };

  const handleOpenOverride = (proj: ProjectAdmin) => {
    setOverrideStudent(proj);
    setSelectedSupervisorId(proj.supervisor || '');
    setShowOverrideModal(true);
  };

  const handleSaveOverride = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!overrideStudent || !selectedSupervisorId || !selectedBatchId) return;

    try {
      await apiClient.patch('/admin/allocations/manual/', {
        student_id: overrideStudent.student,
        supervisor_id: Number(selectedSupervisorId),
        batch_id: selectedBatchId,
      });
      notify.success(`Đã override phân công thủ công cho SV ${overrideStudent.student_reg_no} thành công!`);
      setShowOverrideModal(false);
      setOverrideStudent(null);
      await fetchBatches();
      await fetchData();
    } catch (err: any) {
      notifyError('Lỗi điều chỉnh phân công', err);
    }
  };

  const handleOpenSupplementary = async () => {
    if (!selectedBatchId || togglingSupplementary) return;
    const ok = await confirmDialog(
      'Mở đăng ký nguyện vọng bổ sung cho sinh viên chưa có GVHD? (Các sinh viên đã có GVHD sẽ được giữ nguyên tuyệt đối)',
      {
        title: 'Mở đăng ký nguyện vọng bổ sung',
        confirmText: 'Mở ĐK bổ sung',
      }
    );
    if (!ok) return;
    try {
      setTogglingSupplementary(true);
      const res = await apiClient.post(`/admin/batches/${selectedBatchId}/supplementary/open/`);
      notify.success(res.data?.message || 'Đã mở đăng ký bổ sung cho SV chưa có GVHD.');
      await fetchBatches();
      await fetchData();
    } catch (err: any) {
      notifyError('Không thể mở ĐK bổ sung', err);
    } finally {
      setTogglingSupplementary(false);
    }
  };

  const handleFinalizeSupplementary = async () => {
    if (!selectedBatchId || togglingSupplementary) return;
    const ok = await confirmDialog(
      'Chốt đăng ký bổ sung & tự động chạy ghép GVHD cho các SV còn thiếu (không xáo trộn SV đã ghép)?',
      {
        title: 'Chốt đăng ký bổ sung',
        confirmText: 'Chốt & tự động ghép',
      }
    );
    if (!ok) return;
    try {
      setTogglingSupplementary(true);
      const res = await apiClient.post(`/admin/batches/${selectedBatchId}/supplementary/finalize/`, {
        run_auto_allocate: true,
      });
      if (res.data?.allocation) setMatchResult(res.data.allocation);
      notify.success(res.data?.message || 'Đã chốt đăng ký bổ sung thành công!');
      await fetchBatches();
      await fetchData();
    } catch (err: any) {
      notifyError('Lỗi chốt ĐK bổ sung', err);
    } finally {
      setTogglingSupplementary(false);
    }
  };

  return (
    <AdminLayout>
      <div className="utc-allocations-portal">
        {/* Header Bar */}
        <div className="utc-allocations-header-bar">
          <div className="utc-batch-select-group">
            <label>🎯 Đợt Đồ Án Tốt Nghiệp:</label>
            <select
              value={selectedBatchId || ''}
              onChange={(e) => {
                const val = Number(e.target.value);
                setSelectedBatchId(val);
                localStorage.setItem('utc_selected_batch_id', String(val));
              }}
              className="utc-batch-dropdown"
            >
              {batches.map((b) => {
                const code = (b.batch_code || '').trim();
                const name = (b.batch_name || '').trim();
                const prog =
                  b.program_type === 'ENGINEER'
                    ? 'Kỹ Sư'
                    : b.program_type === 'BACHELOR'
                    ? 'Cử Nhân'
                    : 'Cử Nhân & Kỹ Sư';
                const label = code && name && code !== name ? `${code} – ${name} (${prog})` : `${name || code} (${prog})`;
                return (
                  <option key={b.id} value={b.id}>
                    {label}
                  </option>
                );
              })}
            </select>

            {currentBatch && (
              <span className={`utc-stage-badge ${currentBatch.current_stage === 'PHASE_2_LOCKED' ? 'stage-locked' : 'stage-progress'}`}>
                {currentBatch.current_stage === 'PHASE_2_LOCKED'
                  ? '🔒 Khoa Đã Chốt Phân Công'
                  : currentBatch.is_allocation_published
                  ? '📢 Đã Công Bố Kết Quả'
                  : '⏳ Đang Trong Quy Trình Phân Công'}
              </span>
            )}
          </div>

          <div className="utc-alloc-actions">
            <button
              onClick={handleRunMCMF}
              disabled={matching || isAllocationPublished}
              className="utc-btn-gradient-green"
              title={isAllocationPublished ? 'Đợt này đã công bố kết quả phân công' : 'Chạy giải thuật MCMF tối ưu NV1-NV3 và kiểm tra ràng buộc Kỹ sư'}
            >
              <span>⚡</span> {matching ? <><span className="m-spinner" aria-hidden="true" /> Đang chạy tối ưu...</> : 'Chạy Tối Ưu Phân Công (MCMF)'}
            </button>

            <button
              onClick={handleFinalizeAllocation}
              disabled={isAllocationPublished || isAllocationLocked || isSupplementaryOpen}
              className={`utc-btn-warning ${isAllocationLocked ? 'utc-btn-is-locked' : ''}`}
              title={
                isSupplementaryOpen
                  ? 'Vui lòng chốt đăng ký bổ sung trước khi khóa phân công'
                  : isAllocationPublished
                  ? 'Khoa đã chốt và công bố kết quả phân công'
                  : isAllocationLocked
                  ? 'Đợt này đã được chốt phân công (Bước 17)'
                  : 'Khoa chốt danh sách phân công (Bước 17)'
              }
            >
              <span>🔒</span> {isAllocationPublished ? 'Đã Chốt & Công Bố' : isAllocationLocked ? '✓ Đã Chốt Phân Công' : 'Khoa Chốt Phân Công'}
            </button>

            <button
              onClick={handlePublishAllocation}
              disabled={isAllocationPublished || sendingEmails || matching || isSupplementaryOpen}
              className={`utc-btn-primary ${isAllocationLocked && !isAllocationPublished ? 'utc-btn-pulse' : ''}`}
              title={
                isSupplementaryOpen
                  ? 'Vui lòng chốt đăng ký bổ sung trước khi công bố kết quả'
                  : isAllocationPublished
                  ? 'Đã công bố và gửi thông báo kết quả cho toàn bộ GV & SV'
                  : isAllocationLocked
                  ? 'Công bố và gửi email kết quả cho SV & GV (Chuyển sang Giai đoạn 3)'
                  : 'Chốt phân công & Công bố kết quả cho toàn bộ SV & GV (Bước 18 & 19)'
              }
            >
              <span>📢</span> {isAllocationPublished ? '✓ Đã Công Bố & Gửi Thông Báo' : sendingEmails ? 'Đang công bố & gửi thông báo...' : 'Công Bố & Gửi Thông Báo'}
            </button>

            {canToggleSupplementary && !isSupplementaryOpen && (
              <button
                onClick={handleOpenSupplementary}
                disabled={togglingSupplementary || matching}
                className="utc-btn-secondary"
                style={{ background: '#fff7ed', color: '#c2410c', border: '1px solid #fdba74', padding: '0.55rem 0.9rem', borderRadius: '8px', fontWeight: 700, cursor: 'pointer' }}
                title="Mở lại đăng ký nguyện vọng bổ sung cho SV chưa có GVHD mà không xáo trộn SV đã có GVHD"
              >
                <span>🔓</span> {togglingSupplementary ? <><span className="m-spinner" aria-hidden="true" /> Đang mở...</> : 'Mở ĐK Bổ Sung'}
              </button>
            )}

            {isSupplementaryOpen && (
              <button
                onClick={handleFinalizeSupplementary}
                disabled={togglingSupplementary || matching}
                className="utc-btn-gradient-green"
                title="Chốt đăng ký bổ sung & chạy MCMF ghép cho riêng SV chưa có GVHD"
              >
                <span>✅</span> {togglingSupplementary ? <><span className="m-spinner" aria-hidden="true" /> Đang chốt & ghép...</> : 'Chốt ĐK Bổ Sung & Ghép SV'}
              </button>
            )}
          </div>
        </div>

        {isSupplementaryOpen && (
          <div style={{ marginBottom: '1rem', padding: '0.85rem 1.15rem', borderRadius: '10px', background: '#fffbeb', border: '1px solid #f59e0b', color: '#92400e', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
            <div>
              <strong>🔓 Đang Mở Đăng Ký Nguyện Vọng Bổ Sung</strong>
              <div style={{ fontSize: '0.85rem', marginTop: '2px' }}>
                Các sinh viên chưa có GVHD có thể gửi/cập nhật nguyện vọng tại Cổng Sinh viên. Sinh viên đã có GVHD được giữ nguyên 100%. Hãy nhấn <b>"Chốt ĐK Bổ Sung & Ghép SV"</b> khi kết thúc thời gian bổ sung.
              </div>
            </div>
          </div>
        )}

        {/* Workflow Stepper Guide */}
        <div className="utc-workflow-stepper">
          <div className={`utc-wf-step ${totalAssigned > 0 ? 'completed' : 'active'}`}>
            <span className="utc-wf-index">{totalAssigned > 0 ? '✓' : '1'}</span>
            <div className="utc-wf-content">
              <strong>1. Phân Công GVHD</strong>
              <span>
                {unassignedCount === 0 && totalAssigned > 0
                  ? `Đã phân công đủ 100% (${totalAssigned} SV)`
                  : totalAssigned > 0
                  ? `Đã ghép ${totalAssigned}/${studentProjects.length} SV (Còn ${unassignedCount} SV)`
                  : 'Chạy MCMF hoặc gán thủ công'}
              </span>
            </div>
          </div>
          <div className="utc-wf-divider" />
          <div className={`utc-wf-step ${isAllocationLocked || isAllocationPublished ? 'completed' : totalAssigned > 0 && unassignedCount === 0 ? 'ready' : ''}`}>
            <span className="utc-wf-index">{isAllocationLocked || isAllocationPublished ? '✓' : '2'}</span>
            <div className="utc-wf-content">
              <strong>2. Khoa Chốt Danh Sách</strong>
              <span>
                {isAllocationPublished || isAllocationLocked
                  ? 'Đã chốt danh sách phân công'
                  : totalAssigned > 0 && unassignedCount === 0
                  ? 'Đã ghép đủ - Sẵn sàng chốt'
                  : 'Chờ phân công đủ SV'}
              </span>
            </div>
          </div>
          <div className="utc-wf-divider" />
          <div className={`utc-wf-step ${isAllocationPublished ? 'completed' : isAllocationLocked ? 'ready active-glow' : ''}`}>
            <span className="utc-wf-index">{isAllocationPublished ? '✓' : '3'}</span>
            <div className="utc-wf-content">
              <strong>3. Công Bố & Thông Báo</strong>
              <span>
                {isAllocationPublished
                  ? 'Đã công bố & chuyển sang GĐ 3'
                  : isAllocationLocked
                  ? 'Sẵn sàng phát lệnh công bố'
                  : 'Gửi kết quả cho toàn bộ GV & SV'}
              </span>
            </div>
          </div>
        </div>

        {/* Rule Indicator Alert */}
        {currentBatch?.program_type === 'ENGINEER' && (
          <div className="utc-rule-banner">
            <span>⚠️</span>
            <div>
              <strong>Quy chuẩn đào tạo Kỹ sư:</strong> Toàn bộ sinh viên thuộc đợt này bắt buộc chỉ được phân công cho Giảng viên có học vị tối thiểu là <strong>Tiến sĩ (TS, PGS.TS, GS.TS)</strong>. Các giảng viên học vị Thạc sĩ sẽ tự động bị loại khỏi danh sách ghép nối.
            </div>
          </div>
        )}

        {/* Metric Cards */}
        <div className="utc-metrics-strip">
          <div className="utc-metric-card">
            <span className="utc-metric-title">Tổng Chỉ Tiêu Capacity</span>
            <span className="utc-metric-num">{totalQuota}</span>
            <span className="utc-metric-sub">Tính theo hệ số học vị GV</span>
          </div>
          <div className="utc-metric-card">
            <span className="utc-metric-title">Tổng Sinh Viên</span>
            <span className="utc-metric-num text-purple">{studentProjects.length}</span>
            <span className="utc-metric-sub">Sinh viên thuộc đợt này</span>
          </div>
          <div className="utc-metric-card">
            <span className="utc-metric-title">Đã Phân Công</span>
            <span className="utc-metric-num text-emerald">{totalAssigned}</span>
            <span className="utc-metric-sub">Sinh viên đã có GVHD</span>
          </div>
          <div className="utc-metric-card">
            <span className="utc-metric-title">Chưa Phân Công</span>
            <span className="utc-metric-num text-amber">{unassignedCount}</span>
            <span className="utc-metric-sub">Chờ chạy MCMF hoặc gán</span>
          </div>
        </div>

        {/* Matching Result Alert */}
        {matchResult && (
          <div className="utc-match-feedback">
            <div className="utc-match-feedback-header">
              <h4>🎉 Kết Quả Đề Xuất Phân Công Tối Ưu:</h4>
              <span>
                Ghép thành công: <strong>{matchResult.matched_count}</strong> | Chưa phân: <strong>{matchResult.unassigned_count}</strong>
              </span>
            </div>
            {matchResult.unassigned && matchResult.unassigned.length > 0 && (
              <div className="utc-unassigned-warning">
                <strong>Sinh viên chưa được phân:</strong>
                <ul>
                  {matchResult.unassigned.map((u: any, idx: number) => (
                    <li key={idx}>
                      {u.student_name} ({u.registration_no}) - Lý do: {u.reason}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {/* Main Content: Projects & Quotas */}
        <div className="utc-allocations-split">
          {/* Projects Table */}
          <div className="utc-panel-card">
            <div className="utc-panel-head">
              <h4>📋 Danh Sách Phân Công Sinh Viên & Đề Tài ({projects.length})</h4>
              <span className="text-muted">Khoa có thể Review & Override chỉnh sửa thủ công</span>
            </div>

            {loading ? (
              <div className="utc-loading-text">Đang tải dữ liệu...</div>
            ) : projects.length === 0 ? (
              <div className="utc-empty-text">Chưa có sinh viên nào trong đợt này.</div>
            ) : (
              <div className="utc-table-container">
                <table className="m-stagger utc-custom-table">
                  <thead>
                    <tr>
                      <th>MSSV</th>
                      <th>Sinh Viên</th>
                      <th>Hệ ĐT</th>
                      <th>GV Hướng Dẫn</th>
                      <th>Hành Động</th>
                    </tr>
                  </thead>
                  <tbody>
                    {projects.map((proj) => {
                      const isOfferedTopic = !proj.student;
                      const isUnassigned = proj.student && !proj.supervisor;

                      return (
                        <tr key={proj.id} style={isUnassigned ? { backgroundColor: 'rgba(245, 158, 11, 0.05)' } : undefined}>
                          <td className="font-bold">
                            {isOfferedTopic ? (
                              <span className="text-muted italic text-xs">Đề tài gợi ý</span>
                            ) : (
                              proj.student_reg_no
                            )}
                          </td>
                          <td>
                            {isOfferedTopic ? (
                              <div>
                                <div className="font-semibold text-slate-700">Đề tài mở: {proj.topic_title_vi}</div>
                                <div className="text-xs text-amber-600 font-medium italic">Chưa có nhóm nhận</div>
                              </div>
                            ) : (
                              <div>
                                <div className="font-semibold">{formatFullName(proj.student_name)}</div>
                                <div className="text-xs text-muted">{proj.student_class}</div>
                              </div>
                            )}
                          </td>
                          <td>
                            <span className={`utc-tag-edu ${proj.education_program === 'ENGINEER' ? 'edu-ks' : 'edu-cn'}`}>
                              {proj.education_program === 'ENGINEER' ? '⚙️ Kỹ sư' : '🎓 Cử nhân'}
                            </span>
                          </td>
                          <td>
                            {isOfferedTopic ? (
                              <span className="font-semibold text-slate-800">{formatFullName(proj.supervisor_name)}</span>
                            ) : proj.supervisor ? (
                              <span className="font-semibold text-slate-800">{formatFullName(proj.supervisor_name)}</span>
                            ) : (
                              <div>
                                <span className="utc-tag-edu edu-cn" style={{ background: '#fef3c7', color: '#b45309', border: '1px solid #fde68a' }}>
                                  ⏳ Chưa phân công
                                </span>
                                {proj.preference_1_name && (
                                  <div className="text-xs text-blue-600 font-medium mt-0.5">
                                    ⭐ NV1: {formatFullName(proj.preference_1_name)}
                                  </div>
                                )}
                              </div>
                            )}
                          </td>
                          <td>
                            {isOfferedTopic ? (
                              <span className="text-xs text-slate-400 italic">Đề tài gợi ý GV</span>
                            ) : (
                              <button
                                type="button"
                                onClick={() => handleOpenOverride(proj)}
                                disabled={isAllocationLocked || isAllocationPublished || Boolean(currentBatch?.is_closed)}
                                className="utc-btn-override"
                                style={!proj.supervisor && !isAllocationLocked && !isAllocationPublished && !currentBatch?.is_closed ? { background: '#2563eb', color: '#fff' } : undefined}
                                title={
                                  isAllocationLocked || isAllocationPublished || currentBatch?.is_closed
                                    ? 'Phân công đã chốt hoặc đợt đã đóng, không thể điều chỉnh'
                                    : proj.supervisor
                                    ? 'Chỉnh sửa / Override phân công cho SV này'
                                    : 'Phân công GVHD cho sinh viên này'
                                }
                              >
                                ✏️ {proj.supervisor ? 'Override' : 'Phân công'}
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Supervisors Quotas Table */}
          <div className="utc-panel-card">
            <div className="utc-panel-head">
              <h4>👨‍🏫 Định Mức & Capacity Giảng Viên ({quotas.length})</h4>
              <span className="text-muted">Tự động tính theo hệ số học vị</span>
            </div>

            {loading ? (
              <div className="utc-loading-text">Đang tải danh sách định mức...</div>
            ) : quotas.length === 0 ? (
              <div className="utc-empty-text">Chưa thiết lập Quota cho đợt này.</div>
            ) : (
              <div className="utc-table-container">
                <table className="m-stagger utc-custom-table">
                  <thead>
                    <tr>
                      <th>Giảng Viên</th>
                      <th>Học Vị</th>
                      <th>Hệ Số</th>
                      <th>Tối Đa</th>
                      <th>Đã Gán</th>
                    </tr>
                  </thead>
                  <tbody>
                    {quotas.map((q) => (
                      <tr key={q.id}>
                        <td>
                          <div className="font-semibold">{formatFullName(q.supervisor_name)}</div>
                          <div className="text-xs text-muted">{q.department || 'Khoa CNTT'}</div>
                        </td>
                        <td>
                          <span className="utc-academic-tag">{q.academic_title || 'ThS'}</span>
                        </td>
                        <td className="text-center font-bold text-slate-600">x{q.rank_multiplier || 1.0}</td>
                        <td className="text-center font-bold text-blue-600">{q.max_total_quota}</td>
                        <td className="text-center font-bold text-emerald-600">
                          {q.current_assigned} / {q.max_total_quota}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>

        {/* MODAL: MANUAL OVERRIDE */}
        {showOverrideModal && overrideStudent && (
          <div className="utc-modal-backdrop">
            <div className="utc-modal-card">
              <div className="utc-modal-head">
                <h4>✏️ Khoa Override / Điều Chỉnh Thủ Công GVHD</h4>
                <button onClick={() => setShowOverrideModal(false)} className="utc-btn-close">✕</button>
              </div>
              <form onSubmit={handleSaveOverride}>
                <div className="utc-modal-body">
                  <div className="utc-override-info">
                    <p>Sinh viên: <strong>{formatFullName(overrideStudent.student_name)}</strong> (MSSV: {overrideStudent.student_reg_no})</p>
                    <p>Chương trình: <strong>{overrideStudent.education_program === 'ENGINEER' ? 'Kỹ sư (Yêu cầu GVHD tối thiểu TS)' : 'Cử nhân'}</strong></p>
                    <p>GVHD hiện tại: <strong>{formatFullName(overrideStudent.supervisor_name) || 'Chưa phân công'}</strong></p>
                    {overrideStudent.preference_1_name && (
                      <p style={{ fontSize: '0.82rem', color: '#1d4ed8', marginTop: '0.25rem' }}>
                        💡 Nguyện vọng của SV: <strong>NV1: {formatFullName(overrideStudent.preference_1_name)}</strong>
                        {overrideStudent.preference_2_name ? ` | NV2: ${formatFullName(overrideStudent.preference_2_name)}` : ''}
                      </p>
                    )}
                  </div>

                  <div className="utc-form-group">
                    <label>Chọn Giảng Viên Hướng Dẫn Mới (Override):</label>
                    <select
                      className="utc-input"
                      value={selectedSupervisorId}
                      onChange={(e) => setSelectedSupervisorId(Number(e.target.value))}
                      required
                    >
                      <option value="">-- Chọn giảng viên --</option>
                      {quotas.map((q) => (
                        <option key={q.supervisor} value={q.supervisor}>
                          {formatFullName(q.supervisor_name)} ({q.academic_title || 'ThS'}) - Còn trống: {Math.max(0, q.max_total_quota - q.current_assigned)} chỗ
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="utc-modal-foot">
                  <button type="button" onClick={() => setShowOverrideModal(false)} className="utc-btn-cancel">Hủy</button>
                  <button type="submit" className="utc-btn-primary">Xác Nhận Override</button>
                </div>
              </form>
            </div>
          </div>
        )}
      </div>
    </AdminLayout>
  );
};
