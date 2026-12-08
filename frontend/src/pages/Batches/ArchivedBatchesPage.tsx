import React, { useState, useEffect } from 'react';
import {
  Archive,
  ArrowLeft,
  Download,
  FileText,
  GraduationCap,
  Lock,
  RotateCcw,
  School,
  Search,
  Users,
  X,
} from 'lucide-react';
import { AdminLayout } from '../../components/layout/AdminLayout';
import { apiClient } from '../../api/client';
import { NavLink } from 'react-router-dom';
import SelectedBatchProgress from '../../components/SelectedBatchProgress';
import {
  confirmDialog,
  getBlobErrorMessage,
  getErrorMessage,
  notify,
} from '../../utils/notify';
import './BatchesPage.css';

interface AcademicBatch {
  id: number;
  batch_code: string;
  batch_name: string;
  program_type: 'BACHELOR' | 'ENGINEER' | 'BOTH';
  current_stage: string;
  start_date: string | null;
  end_date: string | null;
  is_active: boolean;
  is_closed: boolean;
  student_count: number;
  project_count: number;
  created_at?: string;
  classes: Array<{
    id: number;
    class_code: string;
    class_name: string;
    program_type: string;
    education_program: string;
    class_group: string;
    student_count: number;
  }>;
}

const getArchivedStageLabel = (stage: string) => {
  switch (stage) {
    case 'COMPLETED':
      return 'Hoàn tất (COMPLETED)';
    case 'PHASE_6_DEFENSE':
      return 'Đóng ở GĐ 6 (Bảo vệ)';
    case 'PHASE_5_IN_PROGRESS':
      return 'Đóng ở GĐ 5 (Thực hiện)';
    case 'PHASE_4_ELIGIBILITY':
      return 'Đóng ở GĐ 4 (Xét ĐK)';
    case 'PHASE_3_TOPIC':
      return 'Đóng ở GĐ 3 (Đề tài/Đề cương)';
    case 'PHASE_2_ALLOCATING':
    case 'PHASE_2_LOCKED':
      return 'Đóng ở GĐ 2 (Phân công)';
    default:
      return stage ? `Đã lưu trữ (${stage})` : 'Đã lưu trữ';
  }
};

const renderEduProgramBadge = (program?: string) => {
  if (program === 'ENGINEER') {
    return <span className="utc-badge-edu edu-ks">Kỹ sư</span>;
  }
  if (program === 'BOTH') {
    return <span className="utc-badge-edu edu-both">Cử nhân &amp; Kỹ sư</span>;
  }
  return <span className="utc-badge-edu edu-cn">Cử nhân</span>;
};

export const ArchivedBatchesPage: React.FC = () => {
  const [batches, setBatches] = useState<AcademicBatch[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedBatchId, setSelectedBatchId] = useState<number | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [programFilter, setProgramFilter] = useState<'ALL' | 'BACHELOR' | 'ENGINEER' | 'BOTH'>('ALL');

  const [batchDetailTab, setBatchDetailTab] = useState<'students' | 'classes'>('students');
  const [students, setStudents] = useState<any[]>([]);
  const [studentsLoading, setStudentsLoading] = useState(false);
  const [studentSearch, setStudentSearch] = useState('');

  const fetchBatches = async (preferredBatchId?: number | null) => {
    try {
      setLoading(true);
      const res = await apiClient.get(`/admin/batches/?_t=${Date.now()}`);
      const list: AcademicBatch[] = Array.isArray(res.data) ? res.data : (res.data?.results || []);
      const archived = list.filter((b) => b.is_closed || b.is_active === false || b.current_stage === 'COMPLETED');
      setBatches(archived);
      const targetId = preferredBatchId !== undefined ? preferredBatchId : selectedBatchId;
      if (archived.length > 0 && (!targetId || !archived.some((b) => b.id === targetId))) {
        setSelectedBatchId(archived[0].id);
      } else if (archived.length === 0) {
        setSelectedBatchId(null);
      }
    } catch (err) {
      console.error('Error fetching archived batches:', err);
      setBatches([]);
      notify.error(`Không thể tải kho lưu trữ đợt đồ án: ${getErrorMessage(err)}`);
    } finally {
      setLoading(false);
    }
  };

  const fetchStudents = async (batchId: number) => {
    try {
      setStudentsLoading(true);
      const res = await apiClient.get(`/admin/users/?user_type=student&batch_id=${batchId}&_t=${Date.now()}`);
      const list = Array.isArray(res.data) ? res.data : (res.data?.users || res.data?.results || []);
      setStudents(list);
    } catch (err) {
      console.error('Error fetching students:', err);
      setStudents([]);
    } finally {
      setStudentsLoading(false);
    }
  };

  useEffect(() => {
    fetchBatches();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (selectedBatchId) {
      fetchStudents(selectedBatchId);
    } else {
      setStudents([]);
    }
  }, [selectedBatchId]);

  const handleReopenBatch = async (batchId: number, e?: React.MouseEvent) => {
    if (e) e.stopPropagation();
    const ok = await confirmDialog(
      'Bạn có chắc chắn muốn MỞ LẠI đợt đồ án này? Đợt sẽ được chuyển lại sang danh sách Đợt Đang Hoạt Động.',
      {
        title: 'Mở lại đợt đồ án đã lưu trữ',
        confirmText: 'Mở lại đợt',
        variant: 'warning',
      }
    );
    if (!ok) return;
    try {
      const nextFallback = batches.find((b) => b.id !== batchId)?.id ?? null;
      setBatches((prev) => prev.filter((b) => b.id !== batchId));
      if (selectedBatchId === batchId) {
        setSelectedBatchId(nextFallback);
      }
      const res = await apiClient.post(`/admin/batches/${batchId}/reopen/`);
      notify.success(res.data?.message || 'Đã mở lại đợt đồ án thành công!');
      await fetchBatches(selectedBatchId === batchId ? nextFallback : selectedBatchId);
    } catch (err: any) {
      notify.error(`Lỗi mở lại đợt: ${getErrorMessage(err)}`);
      await fetchBatches();
    }
  };

  const handleExportStudents = async (batchId: number, e?: React.MouseEvent) => {
    if (e) e.stopPropagation();
    try {
      notify.info('Đang tạo file Excel xuất danh sách sinh viên...');
      const res = await apiClient.get(`/admin/students/export-excel/?batch_id=${batchId}`, {
        responseType: 'blob',
      });
      const blob = new Blob([res.data], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      });
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', `Ho_So_Luu_Tru_Dot_${batchId}_Sinh_Vien.xlsx`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
      notify.success('Xuất file Excel hồ sơ lưu trữ thành công!');
    } catch (err: any) {
      notify.error(`Lỗi xuất file Excel: ${await getBlobErrorMessage(err)}`);
    }
  };

  const filteredBatches = batches.filter((b) => {
    const matchesSearch =
      !searchQuery.trim() ||
      b.batch_code.toLowerCase().includes(searchQuery.trim().toLowerCase()) ||
      b.batch_name.toLowerCase().includes(searchQuery.trim().toLowerCase());
    const matchesProg = programFilter === 'ALL' || b.program_type === programFilter;
    return matchesSearch && matchesProg;
  });

  const currBatch = batches.find((b) => b.id === selectedBatchId);

  const filteredStudents = students.filter((s) => {
    if (!studentSearch.trim()) return true;
    const q = studentSearch.trim().toLowerCase();
    const fullName = (s.full_name || `${s.last_name || ''} ${s.first_name || ''}`).toLowerCase();
    const regNo = (s.student_profile?.registration_no || s.username || '').toLowerCase();
    const cls = (
      s.student_profile?.class_name ||
      s.student_profile?.course_class?.class_name ||
      s.student_profile?.department ||
      ''
    ).toLowerCase();
    const eml = (s.email || '').toLowerCase();
    return fullName.includes(q) || regNo.includes(q) || cls.includes(q) || eml.includes(q);
  });

  const totalStudents = batches.reduce((sum, b) => sum + (b.student_count || 0), 0);
  const totalProjects = batches.reduce((sum, b) => sum + (b.project_count || 0), 0);

  return (
    <AdminLayout>
      <div className="utc-batches-portal">
        {/* Header Bar */}
        <div className="utc-batches-header-bar" style={{ borderLeft: '5px solid #64748b' }}>
          <div className="utc-batches-header-info">
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
              <Archive size={22} color="#475569" />
              <h3 style={{ margin: 0 }}>Kho Lưu Trữ Đợt Đồ Án Tốt Nghiệp (Đã Hoàn Tất)</h3>
            </div>
            <p>Hồ sơ lưu trữ các đợt đồ án đã khóa sổ và kết thúc. Bạn có thể tra cứu lịch sử sinh viên, xuất bảng điểm hoặc mở lại đợt nếu cần bổ sung.</p>
          </div>

          <div className="utc-batches-actions">
            <NavLink to="/batches" className="utc-btn-outline">
              <ArrowLeft size={16} />
              <span>Về Đợt Đang Hoạt Động</span>
            </NavLink>
          </div>
        </div>

        {/* Summary Metrics Cards */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(220px, 100%), 1fr))', gap: '1rem' }}>
          <div className="utc-panel-card" style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
            <span style={{ width: 46, height: 46, borderRadius: 12, background: '#f1f5f9', color: '#475569', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
              <Archive size={22} />
            </span>
            <div>
              <div style={{ fontSize: '1.4rem', fontWeight: 700, color: '#0f172a' }}>{batches.length}</div>
              <div style={{ fontSize: '0.85rem', color: '#64748b' }}>Đợt ĐATN Đã Lưu Trữ</div>
            </div>
          </div>

          <div className="utc-panel-card" style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
            <span style={{ width: 46, height: 46, borderRadius: 12, background: '#ecfdf5', color: '#047857', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
              <GraduationCap size={22} />
            </span>
            <div>
              <div style={{ fontSize: '1.4rem', fontWeight: 700, color: '#047857' }}>{totalStudents}</div>
              <div style={{ fontSize: '0.85rem', color: '#64748b' }}>Sinh Viên Đã Hoàn Thành</div>
            </div>
          </div>

          <div className="utc-panel-card" style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
            <span style={{ width: 46, height: 46, borderRadius: 12, background: '#eff6ff', color: '#1d4ed8', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
              <FileText size={22} />
            </span>
            <div>
              <div style={{ fontSize: '1.4rem', fontWeight: 700, color: '#1d4ed8' }}>{totalProjects}</div>
              <div style={{ fontSize: '0.85rem', color: '#64748b' }}>Đề Tài Đồ Án Nghiệm Thu</div>
            </div>
          </div>
        </div>

        {/* Filter Bar */}
        <div className="utc-panel-card" style={{ display: 'flex', gap: '1rem', alignItems: 'center', flexWrap: 'wrap', padding: '1rem 1.25rem' }}>
          <div className="utc-search-field" style={{ flex: '1 1 260px', maxWidth: 'none' }}>
            <span className="utc-search-field-icon">
              <Search size={16} />
            </span>
            <input
              type="text"
              placeholder="Tìm kiếm mã đợt hoặc tên đợt đã lưu trữ..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="utc-search-input"
            />
            {searchQuery && (
              <button
                type="button"
                className="utc-search-clear-btn"
                onClick={() => setSearchQuery('')}
                aria-label="Xóa từ khóa"
              >
                <X size={14} />
              </button>
            )}
          </div>

          <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
            <span style={{ fontSize: '0.85rem', color: '#64748b', fontWeight: 600 }}>Hệ đào tạo:</span>
            <select
              value={programFilter}
              onChange={(e) => setProgramFilter(e.target.value as any)}
              className="utc-batch-dropdown"
            >
              <option value="ALL">Tất cả hệ</option>
              <option value="BACHELOR">Cử Nhân</option>
              <option value="ENGINEER">Kỹ Sư</option>
              <option value="BOTH">Cả Hai</option>
            </select>
          </div>
        </div>

        {/* Archived Batches Grid */}
        {loading ? (
          <div className="utc-loading-box">Đang tải hồ sơ các đợt đồ án đã kết thúc...</div>
        ) : filteredBatches.length === 0 ? (
          <div className="utc-empty-box">
            <div style={{ fontSize: '1.05rem', fontWeight: 600, color: '#334155', marginBottom: '0.4rem' }}>
              {batches.length === 0
                ? 'Chưa có đợt đồ án nào được kết thúc hoặc lưu trữ.'
                : 'Không tìm thấy đợt lưu trữ nào khớp với từ khóa tìm kiếm.'}
            </div>
            <p style={{ color: '#64748b', fontSize: '0.88rem', margin: '0 auto 1.25rem', maxWidth: 520 }}>
              Khi bạn nhấn nút &quot;Kết thúc đợt&quot; tại trang quản lý đợt, đợt đồ án sẽ tự động được đưa vào đây để lưu trữ dài hạn.
            </p>
            <NavLink to="/batches" className="utc-btn-primary">
              Quay lại Quản Lý Đợt Đồ Án
            </NavLink>
          </div>
        ) : (
          <div className="utc-batches-grid">
            {filteredBatches.map((batch) => (
              <div
                key={batch.id}
                onClick={() => setSelectedBatchId(batch.id)}
                className={`utc-batch-card is-archived ${selectedBatchId === batch.id ? 'selected' : ''}`}
              >
                <div className="utc-batch-card-head">
                  <div className="utc-batch-tags-row">
                    <span className="utc-batch-code-tag">{batch.batch_code}</span>
                    <span className={`utc-prog-tag prog-${batch.program_type.toLowerCase()}`}>
                      {batch.program_type === 'ENGINEER' ? 'Kỹ Sư' : batch.program_type === 'BACHELOR' ? 'Cử Nhân' : 'Cả Hai'}
                    </span>
                  </div>
                  <span className="utc-status-pill pill-gray">
                    <Lock size={12} />
                    <span>Đã kết thúc</span>
                  </span>
                </div>

                <h4 className="utc-batch-name">{batch.batch_name}</h4>
                <div className="utc-batch-stage-text">
                  <strong>Trạng thái lưu trữ:</strong>{' '}
                  <span className="utc-stage-badge badge-archived">{getArchivedStageLabel(batch.current_stage)}</span>
                </div>

                <div className="utc-batch-metrics-grid">
                  <div className="utc-metric-item">
                    <span className="utc-metric-value">{batch.student_count || 0}</span>
                    <span className="utc-metric-label">Sinh viên</span>
                  </div>
                  <div className="utc-metric-item">
                    <span className="utc-metric-value">{batch.classes?.length || 0}</span>
                    <span className="utc-metric-label">Lớp học phần</span>
                  </div>
                  <div className="utc-metric-item">
                    <span className="utc-metric-value">{batch.project_count || 0}</span>
                    <span className="utc-metric-label">Đề tài đồ án</span>
                  </div>
                </div>

                <div className="utc-batch-footer">
                  <span className="utc-archive-hint">Nhấp để xem hồ sơ lưu trữ</span>
                  <div className="utc-batch-footer-actions">
                    <button
                      type="button"
                      onClick={(e) => handleExportStudents(batch.id, e)}
                      className="utc-btn-archive-export"
                      title="Xuất file Excel danh sách sinh viên đợt này"
                    >
                      <Download size={13} />
                      <span>Xuất Excel</span>
                    </button>
                    <button
                      type="button"
                      onClick={(e) => handleReopenBatch(batch.id, e)}
                      className="utc-btn-reopen-batch"
                      title="Mở lại đợt đồ án vào danh sách hoạt động"
                    >
                      <RotateCcw size={13} />
                      <span>Mở lại đợt</span>
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Selected Batch Details */}
        {selectedBatchId && currBatch && (
          <div className="utc-panel-card">
            <div className="utc-classes-header">
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap', marginBottom: 4 }}>
                  <span className="utc-pill pill-gray">HỒ SƠ LƯU TRỮ #{currBatch.id}</span>
                  <h4 style={{ margin: 0 }}>{currBatch.batch_name} ({currBatch.batch_code})</h4>
                </div>
                <span className="utc-classes-subtitle">
                  Rà soát hồ sơ sinh viên &amp; các lớp học phần đã hoàn thành trong đợt đồ án
                </span>
              </div>

              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                <button
                  type="button"
                  onClick={() => handleExportStudents(currBatch.id)}
                  className="utc-btn-outline utc-btn-sm"
                >
                  <Download size={14} />
                  <span>Tải Hồ Sơ Excel (.xlsx)</span>
                </button>
                <button
                  type="button"
                  onClick={() => handleReopenBatch(currBatch.id)}
                  className="utc-btn-primary utc-btn-sm"
                >
                  <RotateCcw size={14} />
                  <span>Mở Lại Đợt Này</span>
                </button>
              </div>
            </div>

            <div style={{ marginBottom: '1.25rem' }}>
              <SelectedBatchProgress
                key={`${selectedBatchId}-${currBatch.current_stage}-${currBatch.is_closed}`}
                batchId={selectedBatchId}
              />
            </div>

            <div className="utc-batch-subtabs">
              <button
                type="button"
                className={`utc-batch-subtab-btn ${batchDetailTab === 'students' ? 'active' : ''}`}
                onClick={() => setBatchDetailTab('students')}
              >
                <Users size={15} />
                <span>Danh Sách Sinh Viên Đã Hoàn Thành</span>
                <span className="utc-batch-subtab-badge">{students.length}</span>
              </button>
              <button
                type="button"
                className={`utc-batch-subtab-btn ${batchDetailTab === 'classes' ? 'active' : ''}`}
                onClick={() => setBatchDetailTab('classes')}
              >
                <School size={15} />
                <span>Danh Sách Lớp Học Phần</span>
                <span className="utc-batch-subtab-badge">{currBatch.classes?.length || 0}</span>
              </button>
            </div>

            {batchDetailTab === 'students' ? (
              <div>
                <div className="utc-student-search-bar">
                  <div className="utc-search-field">
                    <span className="utc-search-field-icon">
                      <Search size={15} />
                    </span>
                    <input
                      type="text"
                      placeholder="Tìm sinh viên theo họ tên, MSSV, lớp, email..."
                      value={studentSearch}
                      onChange={(e) => setStudentSearch(e.target.value)}
                      className="utc-search-input"
                    />
                  </div>
                  <span className="text-muted" style={{ fontSize: '0.84rem' }}>
                    Hiển thị <strong>{filteredStudents.length}</strong> / {students.length} sinh viên
                  </span>
                </div>

                {studentsLoading ? (
                  <div className="utc-loading-box">Đang tải danh sách sinh viên lưu trữ...</div>
                ) : filteredStudents.length === 0 ? (
                  <div className="utc-empty-box">Không tìm thấy sinh viên nào trong hồ sơ lưu trữ này.</div>
                ) : (
                  <div className="utc-table-container">
                    <table className="m-stagger utc-modern-table">
                      <thead>
                        <tr>
                          <th style={{ width: '56px', textAlign: 'center' }}>STT</th>
                          <th>MSSV</th>
                          <th>Họ và Tên</th>
                          <th>Hệ Đào Tạo</th>
                          <th>Lớp Sinh Hoạt</th>
                          <th>Email</th>
                          <th>Trạng Thái</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredStudents.map((st, idx) => {
                          const prof = st.student_profile || {};
                          const fullName = st.full_name || `${st.last_name || ''} ${st.first_name || ''}`.trim() || st.username;
                          const className =
                            prof.class_name ||
                            prof.course_class?.class_name ||
                            prof.department ||
                            '—';
                          return (
                            <tr key={st.id}>
                              <td className="text-center text-muted font-bold">{idx + 1}</td>
                              <td className="font-bold font-mono text-blue">{prof.registration_no || st.username}</td>
                              <td className="font-semibold">{fullName}</td>
                              <td>{renderEduProgramBadge(prof.education_program)}</td>
                              <td>{className}</td>
                              <td className="text-muted">{st.email || '—'}</td>
                              <td>
                                <span className="utc-pill pill-green">Đã Lưu Trữ</span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            ) : (
              <div>
                {(!currBatch.classes || currBatch.classes.length === 0) ? (
                  <div className="utc-empty-box">Đợt này không có lớp học phần nào.</div>
                ) : (
                  <div className="utc-table-container">
                    <table className="m-stagger utc-modern-table">
                      <thead>
                        <tr>
                          <th style={{ width: '56px', textAlign: 'center' }}>STT</th>
                          <th>Mã Lớp</th>
                          <th>Tên Lớp Học Phần</th>
                          <th>Hệ Đào Tạo</th>
                          <th>Nhóm Lớp</th>
                          <th style={{ textAlign: 'center' }}>Số Sinh Viên</th>
                        </tr>
                      </thead>
                      <tbody>
                        {currBatch.classes.map((cls, idx) => (
                          <tr key={cls.id}>
                            <td className="text-center text-muted font-bold">{idx + 1}</td>
                            <td className="font-bold font-mono">{cls.class_code}</td>
                            <td className="font-semibold">{cls.class_name}</td>
                            <td>{renderEduProgramBadge(cls.education_program)}</td>
                            <td>{cls.class_group || '—'}</td>
                            <td className="text-center font-bold text-blue">{cls.student_count || 0} sinh viên</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </AdminLayout>
  );
};
