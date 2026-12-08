import React, { useState, useEffect, useCallback } from 'react';
import {
  AlertTriangle,
  Archive,
  Building2,
  CalendarClock,
  Check,
  Download,
  Eye,
  FileSpreadsheet,
  GraduationCap,
  Lock,
  Mail,
  Pencil,
  Phone,
  Plus,
  RefreshCw,
  Rocket,
  RotateCcw,
  Save,
  School,
  Search,
  Settings,
  Trash2,
  Unlock,
  Upload,
  UserPlus,
  Users,
  X,
  Zap,
} from 'lucide-react';
import { AdminLayout } from '../../components/layout/AdminLayout';
import { apiClient } from '../../api/client';
import SelectedBatchProgress from '../../components/SelectedBatchProgress';
import QuotaRow from './QuotaRow';
import { formatDepartmentName } from '../../utils/nameHelper';
import { validatePhoneNumber } from '../../utils/validation';
import {
  confirmDialog,
  getBlobErrorMessage,
  getErrorMessage,
  notify,
} from '../../utils/notify';
import { useModalEscape } from '../../hooks/useModalEscape';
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
  supplementary_open?: boolean;
  student_count: number;
  project_count: number;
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

interface BatchMilestoneItem {
  id: number;
  batch: number;
  name: string;
  stage_number: number;
  start_date: string | null;
  end_date: string | null;
  description: string;
  order_index: number;
  is_active: boolean;
  status?: 'UPCOMING' | 'ACTIVE' | 'EXPIRED' | 'UNSCHEDULED';
  days_left?: number | null;
}

const toDateInputValue = (date: Date): string => {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
};

const todayDateInput = (): string => toDateInputValue(new Date());

const addDaysToDateInput = (value: string, days: number): string => {
  if (!value) return '';
  const [year, month, day] = value.split('-').map(Number);
  return toDateInputValue(new Date(year, month - 1, day + days));
};

interface Department {
  id: number;
  code: string;
  name: string;
  description: string;
  supervisor_count: number;
  supervisors?: SupervisorItem[];
}

interface SupervisorItem {
  id: number;
  supervisor_id: string;
  academic_title: string;
  department_name: string;
  department_obj: number | null;
  department_code?: string;
  academic_rank_multiplier: number;
  phone_number: string;
  research_interest: string;
  user_full_name?: string;
  username?: string;
  email?: string;
  topic_areas?: Array<{ id: number; code: string; name: string }>;
}

const getBatchStageInfo = (stage: string) => {
  switch (stage) {
    case 'PHASE_1_SETUP':
      return { step: 1, label: 'GĐ 1: Khởi tạo đợt', color: '#b45309', bg: '#fef3c7', border: '#fde68a' };
    case 'PHASE_2_ALLOCATING':
    case 'PHASE_2_LOCKED':
      return { step: 2, label: 'GĐ 2: Phân công GVHD', color: '#0369a1', bg: '#e0f2fe', border: '#bae6fd' };
    case 'PHASE_3_TOPIC':
      return { step: 3, label: 'GĐ 3: Duyệt đề tài & Đề cương', color: '#4338ca', bg: '#e0e7ff', border: '#c7d2fe' };
    case 'PHASE_4_ELIGIBILITY':
    case 'PHASE_4_WEEKLY':
      return { step: 4, label: 'GĐ 4: Bản nháp & Xét điều kiện', color: '#6d28d9', bg: '#ede9fe', border: '#ddd6fe' };
    case 'PHASE_5_IN_PROGRESS':
    case 'PHASE_5_REVIEW':
      return { step: 5, label: 'GĐ 5: Thực hiện đồ án', color: '#9d174d', bg: '#fce7f3', border: '#fbcfe8' };
    case 'PHASE_6_DEFENSE':
      return { step: 6, label: 'GĐ 6: Hội đồng & bảo vệ', color: '#be185d', bg: '#fce7f3', border: '#fbcfe8' };
    case 'COMPLETED':
      return { step: 6, label: 'GĐ 6: Chấm điểm & đóng đợt', color: '#047857', bg: '#d1fae5', border: '#a7f3d0' };
    default:
      return { step: 1, label: stage || 'Đang thực hiện', color: '#0369a1', bg: '#e0f2fe', border: '#bae6fd' };
  }
};

export const isPlaceholderClass = (cls: { class_code?: string; student_count?: number }) => {
  if (cls.student_count && cls.student_count > 0) return false;
  const code = (cls.class_code || '').trim().toLowerCase();
  const clean = code.replace(/[\s_\-]+/g, ' ');
  const compact = code.replace(/[^a-z0-9]/g, '');
  const keywords = ['danh sach', 'sinh vien', 'sheet', 'dssv', 'student', 'hoc vien', 'ds sv', 'trang'];
  return (
    keywords.some((k) => code.includes(k) || clean.includes(k)) ||
    ['danhsachsinhvien', 'dssinhvien', 'dssv', 'danhsach', 'sinhvien', 'sheet1', 'sheet2', 'trang1'].some((k) => compact.includes(k))
  );
};

export const BatchesPage: React.FC = () => {
  const [activeTab, setActiveTab] = useState<'batches' | 'archived' | 'departments' | 'supervisors'>('batches');
  const [batches, setBatches] = useState<AcademicBatch[]>([]);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [supervisors, setSupervisors] = useState<SupervisorItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedBatchId, setSelectedBatchId] = useState<number | null>(null);
  const [showBatchConfigModal, setShowBatchConfigModal] = useState(false);

  // Subtabs inside selected batch: 'students' | 'classes' | 'supervisors' | 'milestones'
  const [batchDetailTab, setBatchDetailTab] = useState<'students' | 'classes' | 'supervisors' | 'milestones'>('students');
  const [students, setStudents] = useState<any[]>([]);
  const [studentsLoading, setStudentsLoading] = useState(false);
  const [studentSearch, setStudentSearch] = useState('');

  // Milestones of selected batch
  const [milestones, setMilestones] = useState<BatchMilestoneItem[]>([]);
  const [milestonesLoading, setMilestonesLoading] = useState(false);
  const [editingMilestoneId, setEditingMilestoneId] = useState<number | null>(null);
  const [msName, setMsName] = useState('');
  const [msStage, setMsStage] = useState(1);
  const [msStart, setMsStart] = useState('');
  const [msEnd, setMsEnd] = useState('');
  const [msDesc, setMsDesc] = useState('');
  const [msSaving, setMsSaving] = useState(false);
  const [milestoneVersion, setMilestoneVersion] = useState(0);
  const [deadlinePreview, setDeadlinePreview] = useState<{
    expired_stages: Array<{ milestone_id: number; stage_number: number; name: string; end_date: string | null }>;
    candidates: Array<{
      student_id: number;
      registration_no: string;
      full_name: string;
      failed_stage: number;
      milestone_name: string;
      current_status: string;
      reason: string;
    }>;
    candidate_count: number;
  } | null>(null);
  const [enforcingDeadlines, setEnforcingDeadlines] = useState(false);
  const [showDeadlineCandidates, setShowDeadlineCandidates] = useState(false);

  // Quota của giảng viên trong đợt (GĐ1 - cấu hình chỉ tiêu hướng dẫn)
  const [quotas, setQuotas] = useState<any[]>([]);
  const [quotasLoading, setQuotasLoading] = useState(false);
  const [quotaSearch, setQuotaSearch] = useState('');
  const [showSupervisorPicker, setShowSupervisorPicker] = useState(false);
  const [selectedSupervisorIds, setSelectedSupervisorIds] = useState<number[]>([]);
  const [savingSupervisors, setSavingSupervisors] = useState(false);
  const [supervisorPickerSearch, setSupervisorPickerSearch] = useState('');
  const [supervisorPickerDept, setSupervisorPickerDept] = useState<string>('ALL');

  // New batch form
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [creatingBatch, setCreatingBatch] = useState(false);
  const [newBatchCode, setNewBatchCode] = useState('');
  const [newBatchName, setNewBatchName] = useState('');
  const [newProgramType, setNewProgramType] = useState<'BACHELOR' | 'ENGINEER' | 'BOTH'>('BACHELOR');
  const [newStartDate, setNewStartDate] = useState('');
  const [newEndDate, setNewEndDate] = useState('');

  // Edit batch modal
  const [editingBatch, setEditingBatch] = useState<AcademicBatch | null>(null);
  const [editBatchCode, setEditBatchCode] = useState('');
  const [editBatchName, setEditBatchName] = useState('');
  const [editProgramType, setEditProgramType] = useState<'BACHELOR' | 'ENGINEER' | 'BOTH'>('BACHELOR');
  const [editStartDate, setEditStartDate] = useState('');
  const [editEndDate, setEditEndDate] = useState('');
  const [editBatchSaving, setEditBatchSaving] = useState(false);

  // Import Excel form
  const [showImportModal, setShowImportModal] = useState(false);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState<any>(null);
  // Cơ chế mật khẩu khi import sinh viên vào đợt
  const [importPasswordStrategy, setImportPasswordStrategy] = useState<'MSSV' | 'FIXED' | 'RANDOM'>('FIXED');
  const [importFixedPassword, setImportFixedPassword] = useState('Password@123');

  // Add Manual Student Modal form
  const [showAddStudentModal, setShowAddStudentModal] = useState(false);
  const [addMssv, setAddMssv] = useState('');
  const [addFullName, setAddFullName] = useState('');
  const [addClassId, setAddClassId] = useState<number | ''>('');
  const [addClassName, setAddClassName] = useState('');
  const [addEduProgram, setAddEduProgram] = useState<'BACHELOR' | 'ENGINEER'>('BACHELOR');
  const [addMajor, setAddMajor] = useState<'CNTT' | 'KHMT'>('CNTT');
  const [addEmail, setAddEmail] = useState('');
  const [addPhone, setAddPhone] = useState('');
  const [addLoading, setAddLoading] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);
  const [addErrors, setAddErrors] = useState<{ mssv?: string; fullName?: string; email?: string; phone?: string }>({});
  const [addTouched, setAddTouched] = useState<{ mssv?: boolean; fullName?: boolean; email?: boolean; phone?: boolean }>({});

  const validateMssv = (val: string): string | undefined => {
    const trimmed = val.trim();
    if (!trimmed) return 'Mã sinh viên không được để trống';
    if (!/^\d{9}$/.test(trimmed)) return 'Mã sinh viên UTC phải gồm đúng 9 chữ số (Ví dụ: 201200021)';
    return undefined;
  };

  const validateFullName = (val: string): string | undefined => {
    const trimmed = val.trim();
    if (!trimmed) return 'Họ và tên không được để trống';
    if (trimmed.length < 2) return 'Họ và tên phải có ít nhất 2 ký tự';
    return undefined;
  };

  const validateEmail = (val: string): string | undefined => {
    const trimmed = val.trim();
    if (!trimmed) return undefined;
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) return 'Email không đúng định dạng';
    return undefined;
  };

  const validatePhone = (val: string): string | undefined => validatePhoneNumber(val, false);

  // New Department Modal
  const [showDeptModal, setShowDeptModal] = useState(false);
  const [savingDept, setSavingDept] = useState(false);
  const [deptCode, setDeptCode] = useState('');
  const [deptName, setDeptName] = useState('');
  const [deptDesc, setDeptDesc] = useState('');

  // Edit Department Modal
  const [editingDept, setEditingDept] = useState<Department | null>(null);
  const [savingEditDept, setSavingEditDept] = useState(false);
  const [editDeptCode, setEditDeptCode] = useState('');
  const [editDeptName, setEditDeptName] = useState('');
  const [editDeptDesc, setEditDeptDesc] = useState('');

  // View Supervisors of Department Modal
  const [selectedDeptForSupervisors, setSelectedDeptForSupervisors] = useState<Department | null>(null);
  const [deptSupervisorSearch, setDeptSupervisorSearch] = useState('');
  const [deptSupervisorTitleFilter, setDeptSupervisorTitleFilter] = useState<'ALL' | 'GS_PGS' | 'TS' | 'THS'>('ALL');
  const [deptSearch, setDeptSearch] = useState('');

  // Quick Assign Supervisor to Dept Modal
  const [showAssignSupervisorModal, setShowAssignSupervisorModal] = useState(false);
  const [targetDeptForAssign, setTargetDeptForAssign] = useState<Department | null>(null);
  const [selectedAssignSupervisorId, setSelectedAssignSupervisorId] = useState<number | ''>('');
  const [assigningLoading, setAssigningLoading] = useState(false);

  // Edit Supervisor Modal
  const [editingSupervisor, setEditingSupervisor] = useState<SupervisorItem | null>(null);
  const [savingSupervisor, setSavingSupervisor] = useState(false);
  const [supTitle, setSupTitle] = useState('');
  const [supDeptId, setSupDeptId] = useState<number | ''>('');
  const [supMultiplier, setSupMultiplier] = useState(1.0);
  const [supInterest, setSupInterest] = useState('');
  const [supTopicAreaIds, setSupTopicAreaIds] = useState<number[]>([]);
  const [topicAreas, setTopicAreas] = useState<any[]>([]);

  // View Students in Batch Modal
  const [showStudentsModal, setShowStudentsModal] = useState(false);
  const [studentsModalBatch, setStudentsModalBatch] = useState<AcademicBatch | null>(null);
  const [studentsList, setStudentsList] = useState<any[]>([]);
  const [studentsModalLoading, setStudentsModalLoading] = useState(false);
  const [studentsSearch, setStudentsSearch] = useState('');
  const [studentsFilterClass, setStudentsFilterClass] = useState<string>('ALL');

  const handleOpenStudentsModal = async (batch: AcademicBatch, filterClass: string = 'ALL') => {
    setStudentsModalBatch(batch);
    setStudentsFilterClass(filterClass);
    setStudentsSearch('');
    setShowStudentsModal(true);
    setStudentsModalLoading(true);
    try {
      const res = await apiClient.get('/admin/users/', {
        params: {
          user_type: 'student',
          batch_id: batch.id,
        },
      });
      const list = Array.isArray(res.data) ? res.data : (res.data?.users || res.data?.results || []);
      setStudentsList(list);
    } catch (err) {
      console.error('Lỗi tải danh sách sinh viên đợt:', err);
      setStudentsList([]);
    } finally {
      setStudentsModalLoading(false);
    }
  };

  const fetchBatches = async () => {
    try {
      setLoading(true);
      const res = await apiClient.get(`/admin/batches/?_t=${Date.now()}`);
      const list = Array.isArray(res.data) ? res.data : (res.data?.results || []);
      setBatches(list);
    } catch (err) {
      console.error('Error fetching batches:', err);
      setBatches([]);
    } finally {
      setLoading(false);
    }
  };

  const fetchDepartments = async () => {
    try {
      const res = await apiClient.get('/admin/departments/');
      setDepartments(Array.isArray(res.data) ? res.data : []);
    } catch (err) {
      console.error('Error fetching departments:', err);
    }
  };

  const fetchSupervisors = async () => {
    try {
      const res = await apiClient.get('/admin/users/?user_type=supervisor');
      const users = Array.isArray(res.data) ? res.data : (res.data?.users || res.data?.results || []);
      const supList: SupervisorItem[] = [];
      users.forEach((u: any) => {
        if (u.supervisor_profile) {
          supList.push({
            ...u.supervisor_profile,
            user_full_name: u.full_name || u.supervisor_profile.user_full_name || u.username,
            username: u.username,
            email: u.email || u.supervisor_profile.email || '',
            topic_areas: u.supervisor_profile.topic_areas || []
          });
        }
      });
      setSupervisors(supList);
    } catch (err) {
      console.error('Error fetching supervisors:', err);
    }
  };

  const fetchTopicAreas = async () => {
    try {
      const res = await apiClient.get('/admin/topic-areas/');
      const list = Array.isArray(res.data) ? res.data : (res.data?.results || []);
      setTopicAreas(list);
    } catch (err) {
      console.error('Error fetching topic areas:', err);
      setTopicAreas([]);
    }
  };

  const fetchStudents = async (batchId: number) => {
    try {
      setStudentsLoading(true);
      const res = await apiClient.get(`/admin/users/?user_type=student&batch_id=${batchId}`);
      const list = Array.isArray(res.data) ? res.data : (res.data?.users || res.data?.results || []);
      setStudents(list);
    } catch (err) {
      console.error('Error fetching students of batch:', err);
      setStudents([]);
    } finally {
      setStudentsLoading(false);
    }
  };

  const fetchQuotas = async (batchId: number) => {
    try {
      setQuotasLoading(true);
      const res = await apiClient.get(`/admin/quotas/?batch_id=${batchId}`);
      const list = Array.isArray(res.data) ? res.data : (res.data?.results || []);
      setQuotas(list);
    } catch (err) {
      console.error('Error fetching quotas of batch:', err);
      setQuotas([]);
    } finally {
      setQuotasLoading(false);
    }
  };

  const handleSaveQuota = async (quota: any, maxTotal: number) => {
    try {
      await apiClient.put('/admin/quotas/', [
        {
          id: quota.id,
          max_total_quota: maxTotal,
          viet_anh_quota: quota.viet_anh_quota,
          general_cntt_quota: quota.general_cntt_quota,
        },
      ]);
      notify.success(`Đã cập nhật quota của ${quota.supervisor_name || 'giảng viên'}: ${maxTotal} SV`);
      await fetchQuotas(selectedBatchId!);
    } catch (err: any) {
      notify.error(`Lỗi cập nhật quota: ${getErrorMessage(err)}`);
      throw err;
    }
  };

  const openSupervisorPicker = () => {
    setSelectedSupervisorIds(quotas.map((quota) => Number(quota.supervisor)));
    setSupervisorPickerSearch('');
    setSupervisorPickerDept('ALL');
    setShowSupervisorPicker(true);
  };

  const handleSaveBatchSupervisors = async () => {
    if (!selectedBatchId) return;
    if (selectedSupervisorIds.length === 0) {
      notify.warning('Vui lòng chọn ít nhất một giảng viên tham gia đợt.');
      return;
    }
    try {
      setSavingSupervisors(true);
      const res = await apiClient.post('/admin/quotas/', {
        batch_id: selectedBatchId,
        supervisor_ids: selectedSupervisorIds,
      });
      const list = Array.isArray(res.data) ? res.data : (res.data?.results || []);
      setQuotas(list);
      setShowSupervisorPicker(false);
      notify.success(`Đã cập nhật ${selectedSupervisorIds.length} giảng viên tham gia đợt.`);
    } catch (err: any) {
      notify.error(`Không thể cập nhật giảng viên: ${getErrorMessage(err)}`);
    } finally {
      setSavingSupervisors(false);
    }
  };

  const fetchDeadlinePreview = async (batchId: number) => {
    try {
      const res = await apiClient.get(`/admin/batches/${batchId}/enforce-deadlines/?_t=${Date.now()}`);
      setDeadlinePreview(res.data || null);
    } catch {
      setDeadlinePreview(null);
    }
  };

  const handleEnforceDeadlines = async () => {
    if (!selectedBatchId || !deadlinePreview || deadlinePreview.candidate_count === 0) return;
    if (currBatch?.is_closed || currBatch?.current_stage === 'COMPLETED') {
      notify.error('Đợt đã kết thúc. Không thể loại sinh viên khi đợt đang đóng.');
      return;
    }
    const ok = await confirmDialog(
      `Xác nhận loại ${deadlinePreview.candidate_count} sinh viên chưa hoàn thành các giai đoạn quá hạn ra khỏi đợt ${currBatch?.batch_code}? Hành động này sẽ gỡ sinh viên khỏi đợt, đánh dấu Bị loại (DISQUALIFIED) và gửi thông báo.`,
      {
        title: 'Loại sinh viên quá hạn giai đoạn',
        confirmText: `Loại ${deadlinePreview.candidate_count} sinh viên`,
        danger: true,
      }
    );
    if (!ok) return;
    try {
      setEnforcingDeadlines(true);
      const res = await apiClient.post(`/admin/batches/${selectedBatchId}/enforce-deadlines/`, {});
      const removed = res.data?.removed_count ?? 0;
      notify.success(`Đã loại ${removed} sinh viên quá hạn khỏi đợt ${currBatch?.batch_code}.`);
      setShowDeadlineCandidates(false);
      await Promise.all([
        fetchBatches(),
        fetchStudents(selectedBatchId),
        fetchQuotas(selectedBatchId),
        fetchMilestones(selectedBatchId),
      ]);
      setMilestoneVersion((v) => v + 1);
    } catch (err: any) {
      notify.error(`Lỗi xử lý quá hạn: ${getErrorMessage(err)}`);
    } finally {
      setEnforcingDeadlines(false);
    }
  };

  const fetchMilestones = async (batchId: number) => {
    try {
      setMilestonesLoading(true);
      const res = await apiClient.get(`/admin/batches/${batchId}/milestones/?_t=${Date.now()}`);
      setMilestones(Array.isArray(res.data) ? res.data : []);
      await fetchDeadlinePreview(batchId);
    } catch {
      setMilestones([]);
    } finally {
      setMilestonesLoading(false);
    }
  };

  const resetMilestoneForm = () => {
    setEditingMilestoneId(null);
    setMsName('');
    setMsStage(1);
    setMsStart('');
    setMsEnd('');
    setMsDesc('');
  };

  const handleSaveMilestone = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedBatchId || !msName.trim()) return;
    if (currBatch?.is_closed || currBatch?.current_stage === 'COMPLETED') {
      notify.error('Đợt đã kết thúc. Không thể thay đổi mốc thời gian khi đợt đang đóng.');
      return;
    }
    if (msStart && msEnd && msEnd < msStart) {
      notify.error('Hạn chót không được nhỏ hơn ngày bắt đầu.');
      return;
    }
    try {
      setMsSaving(true);
      const payload = {
        name: msName.trim(),
        stage_number: msStage,
        start_date: msStart ? `${msStart}T08:00:00+07:00` : null,
        end_date: msEnd ? `${msEnd}T23:59:59+07:00` : null,
        description: msDesc.trim(),
      };
      if (editingMilestoneId) {
        await apiClient.patch(`/admin/milestones/${editingMilestoneId}/`, payload);
        notify.success('Đã cập nhật mốc thời gian thành công!');
      } else {
        await apiClient.post(`/admin/batches/${selectedBatchId}/milestones/`, payload);
        notify.success('Đã thêm mốc thời gian mới thành công!');
      }
      resetMilestoneForm();
      await fetchMilestones(selectedBatchId);
      setMilestoneVersion((v) => v + 1);
    } catch (err: any) {
      notify.error(getErrorMessage(err, 'Lỗi lưu mốc thời gian'));
    } finally {
      setMsSaving(false);
    }
  };

  const handleDeleteMilestone = async (milestoneId: number) => {
    if (!selectedBatchId) return;
    if (currBatch?.is_closed || currBatch?.current_stage === 'COMPLETED') {
      notify.error('Đợt đã kết thúc. Không thể xóa mốc thời gian khi đợt đang đóng.');
      return;
    }
    const ok = await confirmDialog('Bạn có chắc chắn muốn xóa mốc thời gian này?', {
      title: 'Xóa mốc thời gian',
      confirmText: 'Xóa mốc',
      danger: true,
    });
    if (!ok) return;
    try {
      await apiClient.delete(`/admin/milestones/${milestoneId}/`);
      notify.success('Đã xóa mốc thời gian.');
      await fetchMilestones(selectedBatchId);
      setMilestoneVersion((v) => v + 1);
    } catch (err: any) {
      notify.error(`Lỗi xóa mốc: ${getErrorMessage(err)}`);
    }
  };

  const handleSeedDefaultMilestones = async () => {
    if (!selectedBatchId) return;
    if (currBatch?.is_closed || currBatch?.current_stage === 'COMPLETED') {
      notify.error('Đợt đã kết thúc. Không thể khởi tạo mốc thời gian khi đợt đang đóng.');
      return;
    }
    const hasExisting = milestones.length > 0;
    if (hasExisting) {
      const ok = await confirmDialog(
        'Đợt đã có mốc thời gian. Bạn có muốn thay thế bằng bộ 6 mốc chuẩn UTC mặc định?',
        {
          title: 'Đặt lại mốc thời gian chuẩn UTC',
          confirmText: 'Thay thế 6 mốc',
          variant: 'warning',
        }
      );
      if (!ok) return;
    }
    try {
      setMsSaving(true);
      await apiClient.post(`/admin/batches/${selectedBatchId}/milestones/seed-default/`, {
        replace: hasExisting,
      });
      notify.success('Đã khởi tạo 6 mốc thời gian chuẩn UTC!');
      await fetchMilestones(selectedBatchId);
      setMilestoneVersion((v) => v + 1);
    } catch (err: any) {
      notify.error(getErrorMessage(err));
    } finally {
      setMsSaving(false);
    }
  };

  useEffect(() => {
    Promise.all([fetchBatches(), fetchDepartments(), fetchSupervisors(), fetchTopicAreas()]);
  }, []);

  useEffect(() => {
    if (selectedBatchId) {
      fetchStudents(selectedBatchId);
      fetchQuotas(selectedBatchId);
      fetchMilestones(selectedBatchId);
    }
  }, [selectedBatchId]);

  useEffect(() => {
    if (selectedBatchId && batches.length > 0) {
      const curr = batches.find((b) => b.id === selectedBatchId);
      if (curr) {
        if (curr.program_type === 'ENGINEER') {
          setAddEduProgram('ENGINEER');
        } else {
          setAddEduProgram('BACHELOR');
        }
      }
    }
  }, [selectedBatchId, batches]);

  const handleCreateBatch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newBatchCode || !newBatchName) return;
    if (!newStartDate || !newEndDate) {
      notify.error('Vui lòng chọn đầy đủ ngày bắt đầu và ngày kết thúc dự kiến.');
      return;
    }
    if (newStartDate < todayDateInput()) {
      notify.error('Ngày bắt đầu không được nằm trong quá khứ.');
      return;
    }
    if (newEndDate < addDaysToDateInput(newStartDate, 50)) {
      notify.error('Ngày kết thúc phải cách ngày bắt đầu ít nhất 50 ngày.');
      return;
    }

    try {
      setCreatingBatch(true);
      await apiClient.post('/admin/batches/', {
        batch_code: newBatchCode.trim(),
        batch_name: newBatchName.trim(),
        program_type: newProgramType,
        start_date: newStartDate || null,
        end_date: newEndDate || null,
        is_active: true,
      });
      setShowCreateModal(false);
      setNewBatchCode('');
      setNewBatchName('');
      setNewProgramType('BACHELOR');
      setNewStartDate('');
      setNewEndDate('');
      notify.success('Tạo đợt đồ án tốt nghiệp mới thành công!');
      await fetchBatches();
    } catch (err: any) {
      notify.error(getErrorMessage(err, 'Lỗi tạo đợt đồ án'));
    } finally {
      setCreatingBatch(false);
    }
  };

  const handleOpenEditBatch = (batch: AcademicBatch, e?: React.MouseEvent) => {
    e?.stopPropagation();
    setEditingBatch(batch);
    setEditBatchCode(batch.batch_code);
    setEditBatchName(batch.batch_name);
    setEditProgramType(batch.program_type);
    setEditStartDate(batch.start_date || '');
    setEditEndDate(batch.end_date || '');
  };

  const handleSaveEditBatch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingBatch) return;
    if (editStartDate && editEndDate) {
      if (editEndDate < editStartDate) {
        notify.error('Ngày kết thúc không được nhỏ hơn ngày bắt đầu.');
        return;
      }
      if (editEndDate < addDaysToDateInput(editStartDate, 50)) {
        notify.error('Ngày kết thúc phải cách ngày bắt đầu ít nhất 50 ngày.');
        return;
      }
    }
    try {
      setEditBatchSaving(true);
      await apiClient.patch(`/admin/batches/${editingBatch.id}/`, {
        batch_code: editBatchCode.trim(),
        batch_name: editBatchName.trim(),
        program_type: editProgramType,
        start_date: editStartDate || null,
        end_date: editEndDate || null,
      });
      setEditingBatch(null);
      notify.success('Đã cập nhật thông tin đợt đồ án!');
      await fetchBatches();
    } catch (err: any) {
      notify.error(getErrorMessage(err, 'Lỗi cập nhật đợt'));
    } finally {
      setEditBatchSaving(false);
    }
  };

  const handleDeleteBatch = async (batch: AcademicBatch, e?: React.MouseEvent) => {
    e?.stopPropagation();
    const hasData = (batch.student_count || 0) > 0 || (batch.project_count || 0) > 0;
    const msg = hasData
      ? `Đợt ${batch.batch_code} đang có ${batch.student_count} sinh viên và ${batch.project_count} đồ án. Bạn có chắc muốn XÓA VĨNH VIỄN đợt này không?`
      : `Bạn có chắc muốn xóa đợt trống "${batch.batch_name}" (${batch.batch_code})?`;
    const ok = await confirmDialog(msg, {
      title: 'Xóa đợt đồ án',
      confirmText: 'Xóa đợt',
      danger: true,
    });
    if (!ok) return;
    try {
      await apiClient.delete(`/admin/batches/${batch.id}/${hasData ? '?force=true' : ''}`);
      if (selectedBatchId === batch.id) {
        setSelectedBatchId(null);
        setShowBatchConfigModal(false);
      }
      notify.success(`Đã xóa đợt ${batch.batch_code}.`);
      await fetchBatches();
    } catch (err: any) {
      notify.error(getErrorMessage(err, 'Không thể xóa đợt'));
    }
  };

  const handleImportExcel = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!importFile || !selectedBatchId) return;

    try {
      setImporting(true);
      setImportResult(null);
      const formData = new FormData();
      formData.append('file', importFile);
      formData.append('batch_id', selectedBatchId.toString());
      formData.append('password_strategy', importPasswordStrategy);
      if (importPasswordStrategy === 'FIXED') {
        formData.append('custom_fixed_password', importFixedPassword || 'Password@123');
      }

      const res = await apiClient.post('/admin/students/import-excel/', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
        // Creating secure password hashes for a large roster is intentionally
        // CPU intensive. Do not inherit the 60-second timeout used by normal
        // API calls or the browser will abort while the backend is still
        // importing students.
        timeout: 300000,
      });
      setImportResult(res.data);
      if (res.data?.success) {
        notify.success(`Import sinh viên thành công! (${res.data.created || 0} mới, ${res.data.updated || 0} cập nhật)`);
      } else {
        notify.info(res.data?.detail || 'Import hoàn tất với một số cảnh báo.');
      }
      fetchBatches();
      fetchStudents(selectedBatchId);
    } catch (err: any) {
      const responseData = err.response?.data;
      if (responseData && typeof responseData === 'object') {
        setImportResult(responseData);
      }
      let msg = responseData?.detail || responseData?.error || responseData?.message;
      if (!msg) {
        if (err.code === 'ECONNABORTED' || err.code === 'ETIMEDOUT') {
          msg = 'Import quá thời gian xử lý 5 phút. Backend có thể vẫn đang hoàn tất dữ liệu; vui lòng tải lại danh sách trước khi thử lại.';
        } else if (err.message === 'Network Error' || !err.response) {
          msg = 'Không thể kết nối đến máy chủ backend (lỗi mạng hoặc quá thời gian xử lý file). Vui lòng thử lại.';
        } else {
          msg = getErrorMessage(err, 'Lỗi xử lý file Excel sinh viên');
        }
      }
      notify.error(msg);
    } finally {
      setImporting(false);
    }
  };

  // Tải file danh sách sinh viên MẪU (dùng để test chức năng Import)
  const handleDownloadSampleRoster = async () => {
    try {
      notify.info('Đang tải file danh sách sinh viên mẫu...');
      const res = await apiClient.get('/admin/students/sample-roster/', {
        responseType: 'blob',
      });
      const blob = new Blob([res.data], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'Danh_Sach_Sinh_Vien_Mau_Import_UTC_K62.xlsx';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
      notify.success('Đã tải file danh sách sinh viên mẫu (216 SV, 9 lớp)!');
    } catch (err: any) {
      notify.error(`Lỗi tải file mẫu: ${await getBlobErrorMessage(err, 'Không thể tải file')}`);
    }
  };

  // Export Students in the exact format of Import Excel
  const handleExportStudents = async () => {
    if (!selectedBatchId) {
      notify.info('Vui lòng chọn một đợt đồ án để xuất danh sách sinh viên!');
      return;
    }
    const targetBatch = batches.find((b) => b.id === selectedBatchId);
    try {
      notify.info('Đang kết xuất file Excel sinh viên chuẩn định dạng import...');
      const res = await apiClient.get(`/admin/students/export-excel/?batch_id=${selectedBatchId}`, {
        responseType: 'blob',
      });
      const blob = new Blob([res.data], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `Danh_Sach_Sinh_Vien_Dot_${targetBatch?.batch_code || selectedBatchId}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
      notify.success('Đã xuất file Excel sinh viên thành công!');
    } catch (err: any) {
      notify.error(`Lỗi xuất file Excel: ${await getBlobErrorMessage(err, 'Không thể tải file')}`);
    }
  };

  // Delete Empty Course Class Handler
  const handleDeleteClass = async (classId: number, classCode: string) => {
    if (currBatch?.is_closed || currBatch?.current_stage === 'COMPLETED') {
      notify.warning('Đợt đã kết thúc, không thể xóa lớp học phần.');
      return;
    }
    const ok = await confirmDialog(`Bạn có chắc chắn muốn xóa lớp học phần "${classCode}"?`, {
      title: 'Xóa lớp học phần',
      confirmText: 'Xóa lớp',
      danger: true,
    });
    if (!ok) return;
    try {
      await apiClient.delete(`/admin/classes/${classId}/`);
      notify.success(`Đã xóa lớp học phần "${classCode}" thành công!`);
      await fetchBatches();
    } catch (err: any) {
      console.error('Lỗi khi xóa lớp học phần:', err);
      notify.error(getErrorMessage(err, 'Không thể xóa lớp học phần này.'));
    }
  };

  // Add Manual Student Handler
  const handleAddStudentSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const mssvErr = validateMssv(addMssv);
    const nameErr = validateFullName(addFullName);
    const emailErr = validateEmail(addEmail);
    const phoneErr = validatePhone(addPhone);

    const newErrors = {
      mssv: mssvErr,
      fullName: nameErr,
      email: emailErr,
      phone: phoneErr,
    };
    setAddErrors(newErrors);
    setAddTouched({ mssv: true, fullName: true, email: true, phone: true });

    if (mssvErr || nameErr || emailErr || phoneErr) {
      notify.error(mssvErr || nameErr || emailErr || phoneErr || 'Vui lòng kiểm tra lại thông tin nhập!');
      return;
    }
    if (!selectedBatchId) {
      notify.error('Vui lòng chọn một đợt đồ án trước khi thêm sinh viên!');
      return;
    }

    setAddLoading(true);
    setAddError(null);

    const parts = addFullName.trim().split(/\s+/);
    const firstName = parts.length > 1 ? parts.pop()! : parts[0];
    const lastName = parts.join(' ');

    const payload: any = {
      user_type: 'student',
      username: addMssv.trim(),
      registration_no: addMssv.trim(),
      first_name: firstName,
      last_name: lastName,
      academic_batch_id: selectedBatchId,
      education_program: addEduProgram,
      major: addMajor,
      email: addEmail.trim() || `${addMssv.trim().toLowerCase()}@sv.utc.edu.vn`,
      phone_number: addPhone.trim(),
      password: 'Sv@123456',
    };

    if (addClassId) {
      payload.course_class_id = Number(addClassId);
    }
    if (addClassName.trim()) {
      payload.class_name = addClassName.trim();
    }

    try {
      await apiClient.post('/admin/users/', payload);
      setShowAddStudentModal(false);
      setAddMssv('');
      setAddFullName('');
      setAddClassId('');
      setAddClassName('');
      setAddEmail('');
      setAddPhone('');
      setAddErrors({});
      setAddTouched({});
      notify.success(`Đã thêm sinh viên ${addMssv.trim()} - ${addFullName.trim()} thành công!`);
      fetchBatches();
      fetchStudents(selectedBatchId);
    } catch (err: any) {
      const errMsg = getErrorMessage(err, 'Không thể thêm sinh viên');
      setAddError(errMsg);
      notify.error(`Thêm sinh viên thất bại: ${errMsg}`);
    } finally {
      setAddLoading(false);
    }
  };

  const handleCreateDepartment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!deptCode.trim() || !deptName.trim()) return;
    try {
      setSavingDept(true);
      await apiClient.post('/admin/departments/', {
        code: deptCode.trim(),
        name: deptName.trim(),
        description: deptDesc.trim(),
      });
      setShowDeptModal(false);
      setDeptCode('');
      setDeptName('');
      setDeptDesc('');
      notify.success('Thêm bộ môn mới thành công!');
      await fetchDepartments();
    } catch (err: any) {
      notify.error(`Lỗi tạo bộ môn: ${getErrorMessage(err)}`);
    } finally {
      setSavingDept(false);
    }
  };

  const getSupervisorsForDept = (dept: Department): SupervisorItem[] => {
    if (dept.supervisors && Array.isArray(dept.supervisors) && dept.supervisors.length > 0) {
      return dept.supervisors;
    }
    return supervisors.filter((s) => {
      if (s.department_obj && s.department_obj === dept.id) return true;
      if (s.department_code && s.department_code.trim().toUpperCase() === dept.code.trim().toUpperCase()) return true;
      if (s.department_name && dept.name && s.department_name.trim().toLowerCase() === dept.name.trim().toLowerCase()) return true;
      return false;
    });
  };

  const formatDeptName = (code: string, originalName: string) => {
    return formatDepartmentName(originalName, code);
  };

  const getDeptColorTheme = (code: string) => {
    const c = (code || '').toUpperCase().trim();
    if (c === 'CNPM') return { badgeClass: 'dept-badge-cnpm', accentBorder: '#0284c7', icon: '💻' };
    if (c === 'HTTT') return { badgeClass: 'dept-badge-httt', accentBorder: '#059669', icon: '🗄️' };
    if (c === 'KHMT') return { badgeClass: 'dept-badge-khmt', accentBorder: '#7c3aed', icon: '🧠' };
    if (c === 'MMT') return { badgeClass: 'dept-badge-mmt', accentBorder: '#d97706', icon: '🌐' };
    return { badgeClass: 'dept-badge-default', accentBorder: '#4f46e5', icon: '🏢' };
  };

  const exportDeptSupervisorsToCSV = (dept: Department, list: SupervisorItem[]) => {
    const headers = ['STT', 'Mã Giảng Viên', 'Họ Và Tên', 'Học Vị / Chức Danh', 'Bộ Môn', 'Email', 'Điện Thoại', 'Hệ Số Capacity', 'Hướng Nghiên Cứu'];
    const rows = list.map((s, idx) => [
      idx + 1,
      s.supervisor_id || '',
      `"${(s.user_full_name || s.username || '').replace(/"/g, '""')}"`,
      s.academic_title || '',
      `"${formatDeptName(dept.code, dept.name).replace(/"/g, '""')}"`,
      (s as any).email || '',
      s.phone_number || '',
      s.academic_rank_multiplier || '1.0',
      `"${(s.research_interest || '').replace(/"/g, '""')}"`,
    ]);
    const csvContent = '\uFEFF' + [headers.join(','), ...rows.map((r) => r.join(','))].join('\n');
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `Danh_sach_GV_${dept.code}_${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  const handleOpenEditDept = (dept: Department, e?: React.MouseEvent) => {
    if (e) e.stopPropagation();
    setEditingDept(dept);
    setEditDeptCode(dept.code);
    setEditDeptName(dept.name);
    setEditDeptDesc(dept.description || '');
  };

  const handleSaveEditDept = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingDept || !editDeptCode.trim() || !editDeptName.trim()) return;
    try {
      setSavingEditDept(true);
      await apiClient.put(`/admin/departments/${editingDept.id}/`, {
        code: editDeptCode.trim(),
        name: editDeptName.trim(),
        description: editDeptDesc.trim(),
      });
      notify.success(`Đã cập nhật bộ môn "${editDeptCode.trim()}" thành công!`);
      setEditingDept(null);
      await Promise.all([fetchDepartments(), fetchSupervisors()]);
    } catch (err: any) {
      notify.error(`Lỗi cập nhật bộ môn: ${getErrorMessage(err)}`);
    } finally {
      setSavingEditDept(false);
    }
  };

  const handleDeleteDept = async (dept: Department, e?: React.MouseEvent) => {
    if (e) e.stopPropagation();
    const count = dept.supervisor_count || getSupervisorsForDept(dept).length;
    const msg =
      count > 0
        ? `Bộ môn "${dept.name}" (${dept.code}) đang có ${count} giảng viên trực thuộc. Nếu xóa, các giảng viên này sẽ ở trạng thái chưa thuộc bộ môn. Bạn vẫn muốn tiếp tục xóa?`
        : `Bạn có chắc chắn muốn xóa bộ môn "${dept.name}" (${dept.code})?`;
    const ok = await confirmDialog(msg, {
      title: 'Xóa bộ môn chuyên môn',
      confirmText: 'Xóa bộ môn',
      danger: true,
    });
    if (!ok) return;
    try {
      await apiClient.delete(`/admin/departments/${dept.id}/`);
      notify.success(`Đã xóa bộ môn ${dept.code} thành công!`);
      fetchDepartments();
      if (selectedDeptForSupervisors?.id === dept.id) {
        setSelectedDeptForSupervisors(null);
      }
    } catch (err: any) {
      notify.error(`Lỗi xóa bộ môn: ${getErrorMessage(err)}`);
    }
  };

  const handleOpenAssignSupervisor = (dept: Department, e?: React.MouseEvent) => {
    if (e) e.stopPropagation();
    setTargetDeptForAssign(dept);
    setSelectedAssignSupervisorId('');
    setShowAssignSupervisorModal(true);
  };

  const handleSaveAssignSupervisor = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetDeptForAssign || !selectedAssignSupervisorId) return;
    try {
      setAssigningLoading(true);
      await apiClient.patch(`/admin/supervisors/${selectedAssignSupervisorId}/profile/`, {
        department_id: targetDeptForAssign.id,
      });
      notify.success(`Đã gán giảng viên vào ${formatDeptName(targetDeptForAssign.code, targetDeptForAssign.name)} thành công!`);
      setShowAssignSupervisorModal(false);
      setSelectedAssignSupervisorId('');
      await Promise.all([fetchSupervisors(), fetchDepartments()]);
    } catch (err: any) {
      notify.error(`Lỗi gán giảng viên: ${getErrorMessage(err)}`);
    } finally {
      setAssigningLoading(false);
    }
  };

  const handleOpenEditSupervisor = (sup: SupervisorItem) => {
    setEditingSupervisor(sup);
    setSupTitle(sup.academic_title || 'ThS');
    setSupDeptId(sup.department_obj || '');
    setSupMultiplier(sup.academic_rank_multiplier || 1.0);
    setSupInterest(sup.research_interest || '');
    const explicitIds = (sup as any).topic_area_ids;
    if (Array.isArray(explicitIds)) {
      setSupTopicAreaIds(explicitIds.map(Number).filter(Boolean));
    } else if (Array.isArray(sup.topic_areas)) {
      setSupTopicAreaIds(
        sup.topic_areas
          .map((t: any) => (typeof t === 'object' ? Number(t.id) : Number(topicAreas.find((a) => a.name === t)?.id)))
          .filter(Boolean)
      );
    } else {
      setSupTopicAreaIds([]);
    }
  };

  const handleSaveSupervisor = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingSupervisor) return;
    try {
      setSavingSupervisor(true);
      await apiClient.patch(`/admin/supervisors/${editingSupervisor.id}/profile/`, {
        academic_title: supTitle,
        department_id: supDeptId ? Number(supDeptId) : null,
        academic_rank_multiplier: supMultiplier,
        research_interest: supInterest,
        topic_area_ids: supTopicAreaIds,
      });
      setEditingSupervisor(null);
      await Promise.all([fetchSupervisors(), fetchDepartments()]);
      notify.success('Đã cập nhật học vị & hệ số capacity của Giảng viên thành công!');
    } catch (err: any) {
      notify.error(`Lỗi cập nhật giảng viên: ${getErrorMessage(err)}`);
    } finally {
      setSavingSupervisor(false);
    }
  };

  const handleCloseBatch = async (batchId: number) => {
    const ok = await confirmDialog(
      'Bạn có chắc chắn muốn KẾT THÚC đợt đồ án này? Sau khi kết thúc, đợt sẽ được chuyển vào Kho lưu trữ các đợt đã hoàn tất.',
      {
        title: 'Kết thúc & Lưu trữ đợt đồ án',
        confirmText: 'Kết thúc đợt',
        danger: true,
      }
    );
    if (!ok) return;
    try {
      setBatches((prev) =>
        prev.map((b) =>
          b.id === batchId ? { ...b, is_closed: true, is_active: false, current_stage: 'COMPLETED' } : b
        )
      );
      const res = await apiClient.post(`/admin/batches/${batchId}/close/`);
      if (selectedBatchId === batchId) {
        setShowBatchConfigModal(false);
      }
      notify.success(res.data?.message || 'Đã kết thúc và chuyển đợt đồ án vào kho lưu trữ thành công!');
      fetchBatches();
    } catch (err: any) {
      notify.error(`Lỗi kết thúc đợt: ${getErrorMessage(err)}`);
      fetchBatches();
    }
  };

  const handleReopenBatch = async (batchId: number, e?: React.MouseEvent) => {
    if (e) e.stopPropagation();
    const ok = await confirmDialog('Bạn có chắc chắn muốn MỞ LẠI đợt đồ án này?', {
      title: 'Mở lại đợt đồ án',
      confirmText: 'Mở lại đợt',
      variant: 'warning',
    });
    if (!ok) return;
    try {
      setBatches((prev) =>
        prev.map((b) =>
          b.id === batchId ? { ...b, is_closed: false, is_active: true } : b
        )
      );
      const res = await apiClient.post(`/admin/batches/${batchId}/reopen/`);
      notify.success(res.data?.message || 'Đã mở lại đợt đồ án thành công!');
      fetchBatches();
    } catch (err: any) {
      notify.error(`Lỗi mở lại đợt: ${getErrorMessage(err)}`);
      fetchBatches();
    }
  };

  const handleOpenBatch = async (batchId: number, e?: React.MouseEvent) => {
    if (e) e.stopPropagation();
    const batch = batches.find((item) => item.id === batchId);
    if (!batch || (batch.student_count || 0) === 0) {
      notify.error('Không thể mở đợt khi chưa có sinh viên. Hãy thêm hoặc import sinh viên trước.');
      return;
    }
    let batchQuotas = batchId === selectedBatchId ? quotas : [];
    if (batchId !== selectedBatchId) {
      try {
        const quotaRes = await apiClient.get(`/admin/quotas/?batch_id=${batchId}`);
        batchQuotas = Array.isArray(quotaRes.data) ? quotaRes.data : (quotaRes.data?.results || []);
      } catch {
        batchQuotas = [];
      }
    }
    if (batchQuotas.length === 0) {
      setSelectedBatchId(batchId);
      setBatchDetailTab('supervisors');
      setShowBatchConfigModal(true);
      notify.warning('Hãy chọn ít nhất một giảng viên tham gia đợt trước khi mở.');
      return;
    }
    const ok = await confirmDialog('Mở đợt cho sinh viên đăng ký nguyện vọng ngay bây giờ?', {
      title: 'Mở đợt đăng ký nguyện vọng',
      confirmText: 'Mở đợt',
    });
    if (!ok) return;
    try {
      const res = await apiClient.post(`/admin/batches/${batchId}/open/`);
      notify.success(res.data?.message || 'Đã MỞ đợt. Sinh viên có thể đăng ký nguyện vọng!');
      fetchBatches();
    } catch (err: any) {
      notify.error(`Lỗi mở đợt: ${getErrorMessage(err)}`);
      fetchBatches();
    }
  };

  const handleOpenStage5 = async (batchId: number, e?: React.MouseEvent) => {
    e?.stopPropagation();
    const ok = await confirmDialog(
      'Mở GĐ5 cho đợt này? Sau khi mở, GVHD có thể giao task và nhận xét báo cáo tuần; sinh viên có thể thực hiện task và nộp báo cáo tiến độ.',
      {
        title: 'Chuyển sang Giai đoạn 5',
        confirmText: 'Mở GĐ5',
      }
    );
    if (!ok) return;

    try {
      await apiClient.patch(`/admin/batches/${batchId}/`, {
        current_stage: 'PHASE_5_IN_PROGRESS',
      });
      setBatches((prev) => prev.map((batch) => (
        batch.id === batchId ? { ...batch, current_stage: 'PHASE_5_IN_PROGRESS' } : batch
      )));
      notify.success('Đã mở GĐ5 – Thực hiện đồ án & Báo cáo tiến độ.');
      fetchBatches();
    } catch (err: any) {
      notify.error(`Không thể mở GĐ5: ${getErrorMessage(err)}`);
    }
  };

  const closeTopMostModal = useCallback(() => {
    if (showStudentsModal) {
      setShowStudentsModal(false);
    } else if (editingSupervisor && !savingSupervisor) {
      setEditingSupervisor(null);
    } else if (showAssignSupervisorModal && !assigningLoading) {
      setShowAssignSupervisorModal(false);
    } else if (selectedDeptForSupervisors) {
      setSelectedDeptForSupervisors(null);
    } else if (editingDept && !savingEditDept) {
      setEditingDept(null);
    } else if (showDeptModal && !savingDept) {
      setShowDeptModal(false);
    } else if (showAddStudentModal && !addLoading) {
      setShowAddStudentModal(false);
    } else if (showImportModal && !importing) {
      setShowImportModal(false);
      setImportFile(null);
      setImportResult(null);
    } else if (showSupervisorPicker && !savingSupervisors) {
      setShowSupervisorPicker(false);
    } else if (editingBatch && !editBatchSaving) {
      setEditingBatch(null);
    } else if (showCreateModal && !creatingBatch) {
      setShowCreateModal(false);
    } else if (showBatchConfigModal && !enforcingDeadlines && !msSaving) {
      setShowBatchConfigModal(false);
    }
  }, [
    showStudentsModal,
    editingSupervisor,
    savingSupervisor,
    showAssignSupervisorModal,
    assigningLoading,
    selectedDeptForSupervisors,
    editingDept,
    savingEditDept,
    showDeptModal,
    savingDept,
    showAddStudentModal,
    addLoading,
    showImportModal,
    importing,
    showSupervisorPicker,
    savingSupervisors,
    editingBatch,
    editBatchSaving,
    showCreateModal,
    creatingBatch,
    showBatchConfigModal,
    enforcingDeadlines,
    msSaving,
  ]);

  const anyModalOpen = Boolean(
    showStudentsModal ||
      editingSupervisor ||
      showAssignSupervisorModal ||
      selectedDeptForSupervisors ||
      editingDept ||
      showDeptModal ||
      showAddStudentModal ||
      showImportModal ||
      showSupervisorPicker ||
      editingBatch ||
      showCreateModal ||
      showBatchConfigModal
  );
  useModalEscape(anyModalOpen, closeTopMostModal);

  // Filter students for table display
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

  const currBatch = batches.find((b) => b.id === selectedBatchId);
  const currentBatchClasses = (currBatch?.classes || []).filter((c) => !isPlaceholderClass(c));
  const activeBatches = batches.filter((b) => !b.is_closed && b.is_active !== false && b.current_stage !== 'COMPLETED');
  const archivedBatches = batches.filter((b) => b.is_closed || b.is_active === false || b.current_stage === 'COMPLETED');

  const filteredQuotas = quotas.filter((q) => {
    if (!quotaSearch.trim()) return true;
    const t = quotaSearch.trim().toLowerCase();
    return (
      (q.supervisor_name || '').toLowerCase().includes(t) ||
      (q.supervisor_id_code || '').toLowerCase().includes(t) ||
      (q.department || '').toLowerCase().includes(t)
    );
  });

  return (
    <AdminLayout>
      <div className="utc-batches-portal">
        {/* Thanh trên cùng luôn bám theo đúng đợt người dùng chọn ở danh sách. */}
        {selectedBatchId && currBatch && (
          <SelectedBatchProgress
            key={`tracked-${selectedBatchId}-${currBatch.current_stage}-${currBatch.is_closed}-${milestoneVersion}`}
            batchId={selectedBatchId}
          />
        )}

        {/* Navigation Tabs */}
        <div className="utc-subnav-tabs">
          <button
            type="button"
            className={`utc-subnav-btn ${activeTab === 'batches' ? 'active' : ''}`}
            onClick={() => {
              setActiveTab('batches');
              setSelectedBatchId(null);
            }}
          >
            <CalendarClock size={16} />
            <span>Đợt Đang Hoạt Động ({activeBatches.length})</span>
          </button>
          <button
            type="button"
            className={`utc-subnav-btn ${activeTab === 'archived' ? 'active' : ''}`}
            onClick={() => {
              setActiveTab('archived');
              setBatchDetailTab('students');
              if (!archivedBatches.some((batch) => batch.id === selectedBatchId)) {
                const nextBatchId = archivedBatches[0]?.id ?? null;
                setSelectedBatchId(nextBatchId);
                if (nextBatchId) localStorage.setItem('utc_selected_batch_id', String(nextBatchId));
              }
            }}
          >
            <Archive size={16} />
            <span>Kho Lưu Trữ Đợt Đã Kết Thúc ({archivedBatches.length})</span>
          </button>
          <button
            type="button"
            className={`utc-subnav-btn ${activeTab === 'departments' ? 'active' : ''}`}
            onClick={() => setActiveTab('departments')}
          >
            <Building2 size={16} />
            <span>Danh Mục Bộ Môn Khoa CNTT</span>
          </button>
          <button
            type="button"
            className={`utc-subnav-btn ${activeTab === 'supervisors' ? 'active' : ''}`}
            onClick={() => setActiveTab('supervisors')}
          >
            <Users size={16} />
            <span>Học Vị &amp; Hướng Nghiên Cứu GV</span>
          </button>
        </div>

        {/* TAB 1: BATCHES & STUDENTS */}
        {activeTab === 'batches' && (
          <>
            <div className="utc-batches-header-bar">
              <div className="utc-batches-header-info">
                <h3>Giai Đoạn 1: Khởi Tạo Đợt Đồ Án &amp; Quản Lý Sinh Viên UTC</h3>
                <p>Khởi tạo đợt đồ án mới. Chọn một đợt bên dưới để quản lý sinh viên và dữ liệu của đợt đó.</p>
              </div>
              <div className="utc-batches-actions">
                <button
                  type="button"
                  onClick={() => setShowCreateModal(true)}
                  className="utc-btn-primary"
                  title="Tạo đợt làm đồ án mới"
                >
                  <Plus size={16} />
                  <span>Tạo đợt ĐATN mới</span>
                </button>
              </div>
            </div>

            {loading ? (
              <div className="utc-loading-box">Đang tải danh sách đợt đồ án...</div>
            ) : activeBatches.length === 0 ? (
              <div className="utc-empty-box" style={{ padding: '2rem', textAlign: 'center' }}>
                <div style={{ fontSize: '1.8rem', marginBottom: '0.4rem' }}>📅</div>
                <div style={{ fontWeight: 600, color: '#1e293b' }}>Hiện tại không có đợt đồ án nào đang mở.</div>
                <p style={{ color: '#64748b', fontSize: '0.88rem', margin: '0.4rem 0 1rem' }}>
                  Bạn có thể nhấn nút "Tạo đợt ĐATN mới" hoặc xem lại các đợt đã hoàn tất tại tab <strong>Kho Lưu Trữ Đợt Đã Kết Thúc</strong>.
                </p>
                <button
                  type="button"
                  onClick={() => setActiveTab('archived')}
                  className="utc-btn-outline"
                  style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
                >
                  <span>🗄️</span> Xem Kho Lưu Trữ ({archivedBatches.length} đợt)
                </button>
              </div>
            ) : (
              <div className="utc-batches-grid">
                {activeBatches.map((batch) => {
                  const stageInfo = getBatchStageInfo(batch.current_stage);
                  const isSelected = selectedBatchId === batch.id;
                  return (
                    <div
                      key={batch.id}
                      onClick={() => {
                        setSelectedBatchId(batch.id);
                        localStorage.setItem('utc_selected_batch_id', String(batch.id));
                      }}
                      className={`utc-batch-card ${isSelected ? 'selected' : ''}`}
                    >
                      {/* Header: Code, Program Type, Status Pill */}
                      <div className="utc-batch-card-head">
                        <div className="utc-batch-tags-row">
                          <span className="utc-batch-code-tag">{batch.batch_code}</span>
                          <span className={`utc-prog-tag prog-${batch.program_type.toLowerCase()}`}>
                            {batch.program_type === 'ENGINEER' ? '⚙️ Kỹ Sư' : batch.program_type === 'BACHELOR' ? '🎓 Cử Nhân' : '🔄 Cả Hai'}
                          </span>
                        </div>
                        <span className={`utc-status-pill ${batch.current_stage === 'PHASE_1_SETUP' ? 'pill-amber' : 'pill-green'}`}>
                          <span className="utc-status-dot"></span>
                          {batch.current_stage === 'PHASE_1_SETUP' ? 'Đang thiết lập' : 'Đang mở'}
                        </span>
                      </div>

                      {/* Title */}
                      <div className="utc-batch-title-row">
                        <h4 className="utc-batch-card-title" title={batch.batch_name}>
                          {batch.batch_name}
                        </h4>
                        {isSelected && (
                          <span className="utc-batch-selected-indicator" title="Đang chọn theo dõi">
                            ✓ Đang chọn
                          </span>
                        )}
                      </div>

                      {/* Stage Progress Stepper (6 UTC Stages) */}
                      <div className="utc-batch-stage-box">
                        <div className="utc-stage-meta">
                          <span className="utc-stage-label">Vòng đời:</span>
                          <span
                            className="utc-stage-badge"
                            style={{ color: stageInfo.color, backgroundColor: stageInfo.bg, borderColor: stageInfo.border }}
                          >
                            {stageInfo.label}
                          </span>
                        </div>
                        <div className="utc-stage-stepper" title={`Tiến độ đợt: Giai đoạn ${stageInfo.step}/6`}>
                          {[1, 2, 3, 4, 5, 6].map((s) => (
                            <div
                              key={s}
                              className={`utc-stage-step-bar ${s < stageInfo.step ? 'done' : s === stageInfo.step ? 'active' : ''}`}
                              title={`Giai đoạn ${s}`}
                            />
                          ))}
                        </div>
                      </div>

                      {/* Key Metrics Grid: Sinh viên, Lớp học phần, Đề tài đồ án */}
                      <div className="utc-batch-metrics-grid">
                        <div className="utc-metric-item">
                          <span className="utc-metric-icon">👥</span>
                          <span className="utc-metric-value">{batch.student_count || 0}</span>
                          <span className="utc-metric-label">Sinh viên</span>
                        </div>
                        <div className="utc-metric-item">
                          <span className="utc-metric-icon">📚</span>
                          <span className="utc-metric-value">{batch.classes?.filter((c) => !isPlaceholderClass(c)).length || 0}</span>
                          <span className="utc-metric-label">Lớp học phần</span>
                        </div>
                        <div className="utc-metric-item">
                          <span className="utc-metric-icon">📋</span>
                          <span className="utc-metric-value">{batch.project_count || 0}</span>
                          <span className="utc-metric-label">Đề tài đồ án</span>
                        </div>
                      </div>

                      {/* Footer Actions */}
                      <div className="utc-batch-card-footer">
                        <div className="utc-batch-actions-primary">
                          <button
                            type="button"
                            className={`utc-btn-track-batch ${isSelected ? 'is-active' : ''}`}
                            onClick={(e) => {
                              e.stopPropagation();
                              setSelectedBatchId(batch.id);
                              localStorage.setItem('utc_selected_batch_id', String(batch.id));
                              const mainEl = document.querySelector('.admin-main-content');
                              if (mainEl) {
                                mainEl.scrollTo({ top: 0, behavior: 'smooth' });
                              } else {
                                window.scrollTo({ top: 0, behavior: 'smooth' });
                              }
                            }}
                            aria-pressed={isSelected}
                          >
                            {isSelected ? <Check size={14} /> : <Eye size={14} />}
                            <span>{isSelected ? 'Đang theo dõi' : 'Theo dõi tiến trình'}</span>
                          </button>
                          <button
                            type="button"
                            className="utc-btn-config-batch"
                            onClick={(e) => {
                              e.stopPropagation();
                              setSelectedBatchId(batch.id);
                              setBatchDetailTab('students');
                              setShowBatchConfigModal(true);
                              localStorage.setItem('utc_selected_batch_id', String(batch.id));
                            }}
                          >
                            <Settings size={14} />
                            <span>Cấu hình đợt</span>
                          </button>
                        </div>

                        <div className="utc-batch-actions-secondary">
                          {batch.current_stage === 'PHASE_1_SETUP' && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                handleOpenBatch(batch.id, e);
                              }}
                              className="utc-btn-open-batch"
                              disabled={(batch.student_count || 0) === 0}
                              title={(batch.student_count || 0) === 0
                                ? 'Phải thêm hoặc import sinh viên trước khi mở đợt'
                                : 'Mở đợt cho sinh viên đăng ký nguyện vọng'}
                            >
                              {(batch.student_count || 0) === 0 ? <Lock size={13} /> : <Unlock size={13} />}
                              <span>{(batch.student_count || 0) === 0 ? 'Chưa có SV' : 'Mở đợt (OPEN)'}</span>
                            </button>
                          )}
                          {['PHASE_3_TOPIC', 'PHASE_4_ELIGIBILITY'].includes(batch.current_stage) && (
                            <button
                              type="button"
                              onClick={(e) => handleOpenStage5(batch.id, e)}
                              className="utc-btn-open-batch"
                              title="Mở Task Board, nhật ký và báo cáo tuần cho sinh viên/GVHD"
                            >
                              <Rocket size={13} />
                              <span>Mở GĐ5</span>
                            </button>
                          )}
                          <button
                            type="button"
                            className="utc-btn-outline utc-btn-sm"
                            onClick={(e) => handleOpenEditBatch(batch, e)}
                            title="Chỉnh sửa tên, mã, thời gian bắt đầu/kết thúc đợt"
                          >
                            <Pencil size={13} />
                            <span>Sửa</span>
                          </button>
                          <button
                            type="button"
                            className="utc-btn-outline utc-btn-sm"
                            onClick={(e) => handleDeleteBatch(batch, e)}
                            title="Xóa đợt đồ án"
                            aria-label={`Xóa đợt ${batch.batch_code}`}
                            style={{ color: '#dc2626', borderColor: '#fecaca' }}
                          >
                            <Trash2 size={13} />
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleCloseBatch(batch.id);
                            }}
                            className="utc-btn-close-batch"
                            title="Kết thúc đợt đồ án này và chuyển vào kho lưu trữ"
                          >
                            <Lock size={13} />
                            <span>Kết thúc đợt</span>
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {/* Batch configuration is opened explicitly from each batch card. */}
            {selectedBatchId && showBatchConfigModal && (() => {
              const isBatchReadOnly = Boolean(currBatch?.is_closed || currBatch?.current_stage === 'COMPLETED');
              return (
              <div
                className="utc-modal-backdrop"
                onMouseDown={(e) => {
                  if (e.target === e.currentTarget && !enforcingDeadlines && !msSaving) {
                    setShowBatchConfigModal(false);
                  }
                }}
              >
                <div className="utc-modal-card utc-batch-config-modal">
                  <div className="utc-modal-head">
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', minWidth: 0 }}>
                      <span
                        style={{
                          width: 38,
                          height: 38,
                          borderRadius: 10,
                          background: '#e0f2fe',
                          color: '#0284c7',
                          display: 'inline-flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          flexShrink: 0,
                        }}
                      >
                        <Settings size={20} />
                      </span>
                      <div style={{ minWidth: 0 }}>
                        <h4>Cấu hình Đợt ĐATN: #{selectedBatchId} – {currBatch?.batch_name}</h4>
                        <p className="utc-classes-subtitle">
                          Quản lý sinh viên, lớp học phần, giảng viên &amp; mốc thời gian của đợt
                        </p>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => setShowBatchConfigModal(false)}
                      className="utc-btn-close"
                      aria-label="Đóng cửa sổ cấu hình đợt"
                    >
                      <X size={18} />
                    </button>
                  </div>
                  <div className="utc-batch-config-body">
              <div className="utc-classes-section">
                <div className="utc-classes-header">
                  <div>
                    <h4>Chức năng cấu hình đợt</h4>
                    <span className="utc-classes-subtitle">Chọn chức năng cần thực hiện cho đợt đang cấu hình</span>
                  </div>
                  <div className="utc-batches-actions">
                    <button
                      type="button"
                      disabled={isBatchReadOnly}
                      onClick={() => {
                        setAddError(null);
                        setAddErrors({});
                        setAddTouched({});
                        if (currBatch && currBatch.program_type !== 'BOTH') {
                          setAddEduProgram(currBatch.program_type);
                        }
                        setShowAddStudentModal(true);
                      }}
                      className="utc-btn-primary"
                      title={isBatchReadOnly ? 'Đợt đã kết thúc' : 'Thêm sinh viên thủ công vào đợt ĐATN đang chọn'}
                    >
                      <UserPlus size={16} />
                      <span>Thêm Sinh Viên</span>
                    </button>
                    <button
                      type="button"
                      disabled={isBatchReadOnly}
                      onClick={() => {
                        setImportFile(null);
                        setImportResult(null);
                        setShowImportModal(true);
                      }}
                      className="utc-btn-emerald"
                      title={isBatchReadOnly ? 'Đợt đã kết thúc' : 'Import sinh viên vào đợt ĐATN đang chọn từ file Excel UTC'}
                    >
                      <FileSpreadsheet size={16} />
                      <span>Import Sinh Viên (Excel)</span>
                    </button>
                    <button
                      type="button"
                      onClick={handleExportStudents}
                      className="utc-btn-outline"
                      title="Xuất danh sách sinh viên của đợt ĐATN đang chọn"
                    >
                      <Upload size={16} />
                      <span>Export Sinh Viên (.xlsx)</span>
                    </button>
                  </div>
                </div>

                <div className="utc-batch-subtabs" role="tablist" aria-label="Các mục cấu hình đợt">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={batchDetailTab === 'students'}
                    className={`utc-batch-subtab-btn ${batchDetailTab === 'students' ? 'active' : ''}`}
                    onClick={() => setBatchDetailTab('students')}
                  >
                    <GraduationCap size={16} />
                    <span>Danh Sách Sinh Viên Thuộc Đợt</span>
                    <span className="utc-batch-subtab-badge">{students.length}</span>
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={batchDetailTab === 'classes'}
                    className={`utc-batch-subtab-btn ${batchDetailTab === 'classes' ? 'active' : ''}`}
                    onClick={() => setBatchDetailTab('classes')}
                  >
                    <School size={16} />
                    <span>Danh Sách Lớp Học Phần</span>
                    <span className="utc-batch-subtab-badge">{currentBatchClasses.length}</span>
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={batchDetailTab === 'supervisors'}
                    className={`utc-batch-subtab-btn ${batchDetailTab === 'supervisors' ? 'active' : ''}`}
                    onClick={() => setBatchDetailTab('supervisors')}
                  >
                    <Users size={16} />
                    <span>Giảng Viên Trong Đợt &amp; Quota</span>
                    <span className="utc-batch-subtab-badge">{quotas.length}</span>
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={batchDetailTab === 'milestones'}
                    className={`utc-batch-subtab-btn ${batchDetailTab === 'milestones' ? 'active' : ''}`}
                    onClick={() => setBatchDetailTab('milestones')}
                  >
                    <CalendarClock size={16} />
                    <span>Mốc Thời Gian (Timeline)</span>
                    <span className="utc-batch-subtab-badge">{milestones.length}</span>
                    {deadlinePreview && deadlinePreview.candidate_count > 0 && !isBatchReadOnly && (
                      <span
                        className="utc-batch-subtab-badge"
                        style={{ background: '#dc2626', color: '#fff', display: 'inline-flex', alignItems: 'center', gap: 3 }}
                        title={`${deadlinePreview.candidate_count} sinh viên quá hạn giai đoạn cần loại`}
                      >
                        <AlertTriangle size={11} /> {deadlinePreview.candidate_count}
                      </span>
                    )}
                  </button>
                </div>

                {/* Subtab Content: Milestones */}
                {batchDetailTab === 'milestones' && (
                  <div style={{ display: 'grid', gap: '1rem' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem' }}>
                      <div>
                        <h4 style={{ margin: 0 }}>Lộ trình các mốc thời gian của đợt {currBatch?.batch_code}</h4>
                        <span style={{ fontSize: '0.82rem', color: '#64748b' }}>
                          Sinh viên &amp; Giảng viên sẽ thấy hạn chót đếm ngược theo các mốc này
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={handleSeedDefaultMilestones}
                        disabled={msSaving || isBatchReadOnly}
                        className="utc-btn-emerald"
                      >
                        <Zap size={16} />
                        <span>{milestones.length > 0 ? 'Đặt lại 6 mốc chuẩn UTC' : 'Tạo nhanh 6 mốc chuẩn UTC'}</span>
                      </button>
                    </div>

                    {isBatchReadOnly && (
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.65rem 0.9rem', borderRadius: '8px', background: '#fef3c7', border: '1px solid #fcd34d', color: '#92400e', fontSize: '0.84rem', fontWeight: 600 }}>
                        <Lock size={15} />
                        <span>Đợt đã kết thúc nên mốc thời gian đang ở chế độ chỉ đọc. Hãy mở lại đợt nếu cần điều chỉnh.</span>
                      </div>
                    )}

                    {deadlinePreview && deadlinePreview.candidate_count > 0 && !isBatchReadOnly && (
                      <div style={{ padding: '0.9rem 1rem', borderRadius: '10px', background: '#fef2f2', border: '1px solid #fecaca', display: 'grid', gap: '0.75rem' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem' }}>
                          <div style={{ color: '#991b1b', fontSize: '0.88rem', lineHeight: 1.45 }}>
                            <strong>Phát hiện {deadlinePreview.candidate_count} sinh viên chưa hoàn thành giai đoạn đã hết hạn</strong>
                            {' '}({deadlinePreview.expired_stages.map((s) => `GĐ ${s.stage_number}`).join(', ')}). Sinh viên sẽ bị loại khỏi đợt đồ án này.
                          </div>
                          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                            <button
                              type="button"
                              className="utc-btn-outline utc-btn-sm"
                              onClick={() => setShowDeadlineCandidates((v) => !v)}
                              style={{ borderColor: '#fca5a5', color: '#991b1b', background: '#fff' }}
                            >
                              <Eye size={14} />
                              <span>{showDeadlineCandidates ? 'Ẩn danh sách' : `Xem ${deadlinePreview.candidate_count} SV`}</span>
                            </button>
                            <button
                              type="button"
                              onClick={handleEnforceDeadlines}
                              disabled={enforcingDeadlines}
                              className="utc-btn-danger utc-btn-sm"
                            >
                              {enforcingDeadlines ? <><span className="m-spinner" aria-hidden="true" /> Đang xử lý...</> : `Loại ${deadlinePreview.candidate_count} SV quá hạn khỏi đợt`}
                            </button>
                          </div>
                        </div>

                        {showDeadlineCandidates && (
                          <div className="utc-classes-table-wrapper">
                            <table className="m-stagger utc-classes-table">
                              <thead>
                                <tr>
                                  <th>MSSV</th>
                                  <th>Họ tên</th>
                                  <th>GĐ quá hạn</th>
                                  <th>Lý do chưa hoàn thành</th>
                                </tr>
                              </thead>
                              <tbody>
                                {deadlinePreview.candidates.map((c) => (
                                  <tr key={c.student_id}>
                                    <td className="font-bold font-mono">{c.registration_no}</td>
                                    <td className="font-semibold">{c.full_name}</td>
                                    <td><span className="utc-pill pill-red">GĐ {c.failed_stage}</span></td>
                                    <td className="text-muted" style={{ fontSize: '0.82rem' }}>{c.reason}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}
                      </div>
                    )}

                    <form onSubmit={handleSaveMilestone} className="utc-milestone-form-grid">
                      <div className="utc-form-group" style={{ marginBottom: 0 }}>
                        <label>Giai đoạn (1–6):</label>
                        <select
                          value={msStage}
                          onChange={(e) => setMsStage(Number(e.target.value))}
                          className="utc-input"
                          disabled={isBatchReadOnly}
                        >
                          <option value={1}>GĐ 1: Khởi tạo đợt</option>
                          <option value={2}>GĐ 2: Nguyện vọng &amp; Phân công</option>
                          <option value={3}>GĐ 3: Đề cương &amp; Ký duyệt</option>
                          <option value={4}>GĐ 4: Xét ĐK &amp; Bản nháp</option>
                          <option value={5}>GĐ 5: Task, Nhật ký &amp; Báo cáo</option>
                          <option value={6}>GĐ 6: Bảo vệ &amp; Chấm điểm</option>
                        </select>
                      </div>
                      <div className="utc-form-group utc-milestone-span-2" style={{ marginBottom: 0 }}>
                        <label>Tên mốc thời gian (*):</label>
                        <input
                          type="text"
                          required
                          disabled={isBatchReadOnly}
                          placeholder="VD: Hạn nộp đề cương chi tiết ĐATN"
                          value={msName}
                          onChange={(e) => setMsName(e.target.value)}
                          className="utc-input"
                        />
                      </div>
                      <div className="utc-form-group" style={{ marginBottom: 0 }}>
                        <label>Ngày bắt đầu:</label>
                        <input
                          type="date"
                          disabled={isBatchReadOnly}
                          value={msStart}
                          onChange={(e) => setMsStart(e.target.value)}
                          className="utc-input"
                        />
                      </div>
                      <div className="utc-form-group" style={{ marginBottom: 0 }}>
                        <label>Hạn chót (Kết thúc):</label>
                        <input
                          type="date"
                          disabled={isBatchReadOnly}
                          value={msEnd}
                          onChange={(e) => setMsEnd(e.target.value)}
                          className="utc-input"
                        />
                      </div>
                      <div className="utc-form-group utc-milestone-span-2" style={{ marginBottom: 0 }}>
                        <label>Ghi chú / Mô tả ngắn:</label>
                        <input
                          type="text"
                          disabled={isBatchReadOnly}
                          placeholder="Hướng dẫn nhanh cho sinh viên & giảng viên..."
                          value={msDesc}
                          onChange={(e) => setMsDesc(e.target.value)}
                          className="utc-input"
                        />
                      </div>
                      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                        <button
                          type="submit"
                          disabled={msSaving || isBatchReadOnly}
                          className="utc-btn-primary"
                        >
                          {msSaving ? (
                            <><span className="m-spinner" aria-hidden="true" /> Đang lưu...</>
                          ) : editingMilestoneId ? (
                            <><Save size={15} /> Cập nhật mốc</>
                          ) : (
                            <><Plus size={15} /> Thêm mốc</>
                          )}
                        </button>
                        {editingMilestoneId && (
                          <button type="button" onClick={resetMilestoneForm} className="utc-btn-cancel">
                            Hủy
                          </button>
                        )}
                      </div>
                    </form>

                    {milestonesLoading ? (
                      <div className="utc-loading-box">Đang tải danh sách mốc thời gian...</div>
                    ) : milestones.length === 0 ? (
                      <div className="utc-empty-box">Chưa có mốc thời gian nào. Hãy nhấn &quot;Tạo nhanh 6 mốc chuẩn UTC&quot; hoặc thêm thủ công phía trên.</div>
                    ) : (
                      <div className="utc-classes-table-wrapper">
                        <table className="m-stagger utc-classes-table">
                          <thead>
                            <tr>
                              <th>GĐ</th>
                              <th>Tên mốc thời gian</th>
                              <th>Bắt đầu</th>
                              <th>Hạn chót</th>
                              <th>Trạng thái</th>
                              <th style={{ width: '120px', textAlign: 'center' }}>Thao tác</th>
                            </tr>
                          </thead>
                          <tbody>
                            {milestones.map((m) => (
                              <tr key={m.id}>
                                <td className="font-bold">GĐ {m.stage_number}</td>
                                <td>
                                  <div className="font-bold">{m.name}</div>
                                  {m.description && <div style={{ fontSize: '0.78rem', color: '#64748b', marginTop: 2 }}>{m.description}</div>}
                                </td>
                                <td>{m.start_date ? new Date(m.start_date).toLocaleDateString('vi-VN') : '—'}</td>
                                <td>{m.end_date ? new Date(m.end_date).toLocaleDateString('vi-VN') : '—'}</td>
                                <td>
                                  <span
                                    className={`utc-pill ${
                                      m.status === 'ACTIVE'
                                        ? 'pill-green'
                                        : m.status === 'EXPIRED'
                                        ? 'pill-red'
                                        : 'pill-blue'
                                    }`}
                                  >
                                    {m.status === 'ACTIVE'
                                      ? `Đang mở${m.days_left !== null && m.days_left !== undefined ? (m.days_left === 0 ? ' (Hạn hôm nay)' : m.days_left > 0 ? ` (Còn ${m.days_left} ngày)` : ` (Quá hạn ${Math.abs(m.days_left)} ngày)`) : ''}`
                                      : m.status === 'EXPIRED'
                                      ? 'Đã qua'
                                      : m.status === 'UPCOMING'
                                      ? 'Sắp tới'
                                      : 'Chưa đặt ngày'}
                                  </span>
                                </td>
                                <td className="text-center">
                                  <div style={{ display: 'inline-flex', gap: '6px' }}>
                                    <button
                                      type="button"
                                      className="utc-btn-outline utc-btn-sm"
                                      title="Chỉnh sửa mốc thời gian"
                                      aria-label={`Chỉnh sửa mốc ${m.name}`}
                                      onClick={() => {
                                        const toLocalDateStr = (iso?: string | null) => {
                                          if (!iso) return '';
                                          const d = new Date(iso);
                                          if (Number.isNaN(d.getTime())) return String(iso).slice(0, 10);
                                          const y = d.getFullYear();
                                          const mNum = String(d.getMonth() + 1).padStart(2, '0');
                                          const day = String(d.getDate()).padStart(2, '0');
                                          return `${y}-${mNum}-${day}`;
                                        };
                                        setEditingMilestoneId(m.id);
                                        setMsName(m.name);
                                        setMsStage(m.stage_number);
                                        setMsStart(toLocalDateStr(m.start_date));
                                        setMsEnd(toLocalDateStr(m.end_date));
                                        setMsDesc(m.description || '');
                                      }}
                                      disabled={isBatchReadOnly}
                                    >
                                      <Pencil size={14} />
                                    </button>
                                    <button
                                      type="button"
                                      className="utc-btn-outline utc-btn-sm"
                                      title="Xóa mốc thời gian"
                                      aria-label={`Xóa mốc ${m.name}`}
                                      style={{ color: '#dc2626', borderColor: '#fca5a5' }}
                                      onClick={() => handleDeleteMilestone(m.id)}
                                      disabled={isBatchReadOnly}
                                    >
                                      <Trash2 size={14} />
                                    </button>
                                  </div>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}

                {/* Subtab Content: Supervisors in batch + quota */}
                {batchDetailTab === 'supervisors' && (
                  <div>
                    <div className="utc-student-search-bar">
                      <div className="utc-search-field">
                        <span className="utc-search-field-icon">
                          <Search size={16} />
                        </span>
                        <input
                          type="text"
                          placeholder="Tìm giảng viên theo tên, mã GV, bộ môn..."
                          value={quotaSearch}
                          onChange={(e) => setQuotaSearch(e.target.value)}
                          className="utc-search-input"
                        />
                        {quotaSearch && (
                          <button
                            type="button"
                            className="utc-search-clear-btn"
                            onClick={() => setQuotaSearch('')}
                            aria-label="Xóa từ khóa"
                          >
                            <X size={14} />
                          </button>
                        )}
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                        <span style={{ fontSize: '0.85rem', color: '#64748b' }}>
                          Hiển thị <strong>{filteredQuotas.length}</strong> / {quotas.length} giảng viên
                        </span>
                        <button
                          type="button"
                          className="utc-btn-primary"
                          onClick={openSupervisorPicker}
                          disabled={isBatchReadOnly}
                        >
                          <UserPlus size={16} />
                          <span>Chọn Giảng Viên Vào Đợt</span>
                        </button>
                      </div>
                    </div>

                    <div
                      style={{
                        background: '#eff6ff',
                        border: '1px solid #bfdbfe',
                        borderRadius: 10,
                        padding: '0.75rem 1rem',
                        marginBottom: '0.9rem',
                        fontSize: '0.83rem',
                        color: '#1e40af',
                      }}
                    >
                      Thiết lập chỉ tiêu (Max Quota) số sinh viên tối đa mỗi giảng viên được phép hướng dẫn trong đợt. Nhấn <strong>Chọn Giảng Viên Vào Đợt</strong> để thêm hoặc điều chỉnh danh sách giảng viên tham gia đợt.
                    </div>

                    {quotasLoading ? (
                      <div className="utc-loading-box">Đang tải danh sách giảng viên &amp; quota...</div>
                    ) : filteredQuotas.length === 0 ? (
                      <div className="utc-empty-box" style={{ padding: '2rem', textAlign: 'center' }}>
                        <div style={{ fontWeight: 700, color: '#1e293b', marginBottom: '0.35rem' }}>
                          Chưa có giảng viên nào trong đợt này.
                        </div>
                        <p style={{ color: '#64748b', fontSize: '0.85rem', margin: 0 }}>
                          Nhấn <strong>Chọn Giảng Viên Vào Đợt</strong> để thêm giảng viên và cấu hình quota.
                        </p>
                      </div>
                    ) : (
                      <div className="utc-classes-table-wrapper">
                        <table className="m-stagger utc-classes-table">
                          <thead>
                            <tr>
                              <th>Mã GV</th>
                              <th>Họ và Tên</th>
                              <th>Học Vị</th>
                              <th>Bộ Môn</th>
                              <th style={{ width: '160px' }}>Max Quota (SV)</th>
                              <th>Đã phân công</th>
                              <th style={{ textAlign: 'center', width: '140px' }}>Hành động</th>
                            </tr>
                          </thead>
                          <tbody>
                            {filteredQuotas.map((q: any) => (
                              <QuotaRow
                                key={q.id}
                                quota={q}
                                onSave={handleSaveQuota}
                                readOnly={isBatchReadOnly}
                              />
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}

                {/* Subtab Content: Students */}
                {batchDetailTab === 'students' && (
                  <div>
                    <div className="utc-student-search-bar">
                      <div className="utc-search-field">
                        <span className="utc-search-field-icon">
                          <Search size={16} />
                        </span>
                        <input
                          type="text"
                          placeholder="Tìm kiếm sinh viên theo MSSV, Họ tên, Lớp, Email..."
                          value={studentSearch}
                          onChange={(e) => setStudentSearch(e.target.value)}
                          className="utc-search-input"
                        />
                        {studentSearch && (
                          <button
                            type="button"
                            className="utc-search-clear-btn"
                            onClick={() => setStudentSearch('')}
                            aria-label="Xóa từ khóa"
                          >
                            <X size={14} />
                          </button>
                        )}
                      </div>
                      <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
                        <span style={{ fontSize: '0.85rem', color: '#64748b' }}>
                          Hiển thị <strong>{filteredStudents.length}</strong> / {students.length} sinh viên
                        </span>
                      </div>
                    </div>

                    {studentsLoading ? (
                      <div className="utc-loading-box">Đang tải danh sách sinh viên...</div>
                    ) : filteredStudents.length === 0 ? (
                      <div className="utc-empty-classes">
                        {students.length === 0
                          ? 'Đợt này chưa có sinh viên nào. Bạn có thể nhấn nút "Thêm Sinh Viên" hoặc "Import Sinh Viên (Excel)" phía trên.'
                          : 'Không tìm thấy sinh viên nào khớp với từ khóa tìm kiếm.'}
                      </div>
                    ) : (
                      <div className="utc-classes-table-wrapper">
                        <table className="m-stagger utc-classes-table">
                          <thead>
                            <tr>
                              <th style={{ width: '56px', textAlign: 'center' }}>STT</th>
                              <th>Mã Sinh Viên (MSSV)</th>
                              <th>Họ và Tên</th>
                              <th>Lớp Sinh Hoạt / HP</th>
                              <th>Hệ Đào Tạo</th>
                              <th>Email</th>
                              <th>Số Điện Thoại</th>
                              <th>Trạng Thái</th>
                            </tr>
                          </thead>
                          <tbody>
                            {filteredStudents.map((st, idx) => {
                              const stdProf = st.student_profile || {};
                              const regNo = stdProf.registration_no || st.username;
                              const fullName = st.full_name || `${st.last_name || ''} ${st.first_name || ''}`.trim() || st.username;
                              const className =
                                stdProf.class_name ||
                                stdProf.course_class?.class_name ||
                                stdProf.department ||
                                stdProf.batch_no ||
                                '—';
                              const eduProg =
                                stdProf.education_program ||
                                stdProf.degree_program ||
                                stdProf.course_class?.education_program ||
                                'BACHELOR';
                              const phone = stdProf.phone_number || st.phone_number || '—';
                              const email = st.email || `${regNo}@sv.utc.edu.vn`;

                              return (
                                <tr key={st.id || idx}>
                                  <td className="text-center font-bold text-gray-500">{idx + 1}</td>
                                  <td className="font-bold font-mono text-blue-700">{regNo}</td>
                                  <td className="font-semibold">{fullName}</td>
                                  <td>{className}</td>
                                  <td>
                                    <span className={`utc-badge-edu ${eduProg === 'ENGINEER' ? 'edu-ks' : 'edu-cn'}`}>
                                      {eduProg === 'ENGINEER' ? 'Kỹ sư' : 'Cử nhân'}
                                    </span>
                                  </td>
                                  <td className="text-muted">{email}</td>
                                  <td>{phone}</td>
                                  <td>
                                    <span className={`utc-badge-status ${st.is_active ? 'is-active' : 'is-locked'}`}>
                                      <span className={`utc-dot ${st.is_active ? 'green' : 'red'}`} />
                                      <span>{st.is_active ? 'Hoạt động' : 'Khóa'}</span>
                                    </span>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}

                {/* Subtab Content: Classes */}
                {batchDetailTab === 'classes' && (
                  <div>
                    {(!currentBatchClasses || currentBatchClasses.length === 0) ? (
                      <div className="utc-empty-classes">Đợt này chưa có dữ liệu lớp học phần. Hãy nhấn nút Import Excel để tạo lớp tự động.</div>
                    ) : (
                      <div className="utc-classes-table-wrapper">
                        <table className="m-stagger utc-classes-table">
                          <thead>
                            <tr>
                              <th>Mã Lớp HP</th>
                              <th>Tên Lớp Học Phần</th>
                              <th>Chương trình</th>
                              <th>Hệ đào tạo</th>
                              <th>Nhóm</th>
                              <th style={{ textAlign: 'center' }}>Số Sinh Viên</th>
                              <th style={{ textAlign: 'center', width: '100px' }}>Thao tác</th>
                            </tr>
                          </thead>
                          <tbody>
                            {currentBatchClasses.map((cls) => (
                              <tr key={cls.id}>
                                <td className="font-bold font-mono">{cls.class_code}</td>
                                <td className="font-semibold">{cls.class_name}</td>
                                <td>
                                  <span className="utc-badge-prog">{cls.program_type}</span>
                                </td>
                                <td>
                                  <span
                                    className={`utc-badge-edu ${
                                      cls.education_program === 'ENGINEER'
                                        ? 'edu-ks'
                                        : cls.education_program === 'BOTH'
                                        ? 'edu-both'
                                        : 'edu-cn'
                                    }`}
                                  >
                                    {cls.education_program === 'ENGINEER'
                                      ? 'Kỹ sư'
                                      : cls.education_program === 'BOTH'
                                      ? 'Cử nhân & Kỹ sư'
                                      : 'Cử nhân'}
                                  </span>
                                </td>
                                <td>{cls.class_group || '—'}</td>
                                <td className="text-center font-bold text-blue-600">{cls.student_count}</td>
                                <td className="text-center">
                                  {cls.student_count === 0 && !isBatchReadOnly ? (
                                    <button
                                      type="button"
                                      className="utc-btn-delete-class"
                                      onClick={() => handleDeleteClass(cls.id, cls.class_code)}
                                      title="Xóa lớp học phần trống này"
                                    >
                                      <Trash2 size={13} />
                                      <span>Xóa</span>
                                    </button>
                                  ) : (
                                    <span className="text-muted">—</span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}
              </div>
                  </div>
                </div>
              </div>
              );
            })()}
          </>
        )}

        {/* TAB ARCHIVED: COMPLETED BATCHES */}
        {activeTab === 'archived' && (
          <>
            <div className="utc-batches-header-bar" style={{ borderLeft: '5px solid #64748b' }}>
              <div className="utc-batches-header-info">
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
                  <span style={{ fontSize: '1.4rem' }}>🗄️</span>
                  <h3 style={{ margin: 0 }}>Kho Lưu Trữ Đợt Đồ Án Tốt Nghiệp UTC (Đã Hoàn Tất)</h3>
                </div>
                <p>Danh sách các đợt đồ án đã khóa sổ và kết thúc. Bạn có thể tra cứu hồ sơ sinh viên, lớp học phần, hoặc mở lại đợt nếu cần chỉnh sửa bổ sung.</p>
              </div>
              <div className="utc-batches-actions">
                <button
                  type="button"
                  onClick={handleExportStudents}
                  className="utc-btn-outline"
                  title="Xuất file Excel danh sách sinh viên đợt lưu trữ đang chọn"
                >
                  <span>📥</span> Xuất Excel Hồ Sơ Đợt Đang Chọn
                </button>
              </div>
            </div>

            {loading ? (
              <div className="utc-loading-box">Đang tải hồ sơ các đợt đồ án đã kết thúc...</div>
            ) : archivedBatches.length === 0 ? (
              <div className="utc-empty-box" style={{ background: '#f8fafc', padding: '2.5rem', textAlign: 'center', borderRadius: '14px', border: '2px dashed #cbd5e1' }}>
                <div style={{ fontSize: '2.5rem', marginBottom: '0.5rem' }}>🗄️</div>
                <div style={{ fontSize: '1.05rem', fontWeight: 600, color: '#334155' }}>
                  Chưa có đợt đồ án nào được kết thúc hoặc lưu trữ.
                </div>
                <p style={{ color: '#64748b', fontSize: '0.88rem', margin: '0.5rem 0 1.25rem' }}>
                  Khi bạn nhấn nút <strong>"Kết thúc đợt"</strong> ở tab Đợt Đang Hoạt Động, đợt sẽ tự động được đưa vào kho lưu trữ này.
                </p>
                <button
                  type="button"
                  onClick={() => setActiveTab('batches')}
                  className="utc-btn-primary"
                  style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
                >
                  <span>←</span> Xem Đợt Đang Hoạt Động
                </button>
              </div>
            ) : (
              <div className="utc-batches-grid">
                {archivedBatches.map((batch) => {
                  const isSelected = selectedBatchId === batch.id;
                  return (
                    <div
                      key={batch.id}
                      onClick={() => {
                        setSelectedBatchId(batch.id);
                        localStorage.setItem('utc_selected_batch_id', String(batch.id));
                      }}
                      className={`utc-batch-card is-archived ${isSelected ? 'selected' : ''}`}
                    >
                      <div className="utc-batch-card-head">
                        <div className="utc-batch-tags-row">
                          <span className="utc-batch-code-tag">{batch.batch_code}</span>
                          <span className={`utc-prog-tag prog-${batch.program_type.toLowerCase()}`}>
                            {batch.program_type === 'ENGINEER' ? '⚙️ Kỹ Sư' : batch.program_type === 'BACHELOR' ? '🎓 Cử Nhân' : '🔄 Cả Hai'}
                          </span>
                        </div>
                        <span className="utc-status-pill pill-gray">
                          <span className="utc-status-dot dot-gray"></span>
                          Đã kết thúc
                        </span>
                      </div>

                      <div className="utc-batch-title-row">
                        <h4 className="utc-batch-card-title">{batch.batch_name}</h4>
                        {isSelected && (
                          <span className="utc-batch-selected-indicator">
                            ✓ Đang chọn
                          </span>
                        )}
                      </div>

                      <div className="utc-batch-stage-box">
                        <div className="utc-stage-meta">
                          <span className="utc-stage-label">Trạng thái:</span>
                          <span className="utc-stage-badge badge-archived">
                            Hoàn tất bảo vệ (COMPLETED)
                          </span>
                        </div>
                        <div className="utc-stage-stepper" title="Đợt đã hoàn tất tất cả 6 giai đoạn">
                          {[1, 2, 3, 4, 5, 6].map((s) => (
                            <div key={s} className="utc-stage-step-bar done" />
                          ))}
                        </div>
                      </div>

                      <div className="utc-batch-metrics-grid">
                        <div className="utc-metric-item">
                          <span className="utc-metric-icon">👥</span>
                          <span className="utc-metric-value">{batch.student_count || 0}</span>
                          <span className="utc-metric-label">Sinh viên</span>
                        </div>
                        <div className="utc-metric-item">
                          <span className="utc-metric-icon">📚</span>
                          <span className="utc-metric-value">{batch.classes?.filter((c) => !isPlaceholderClass(c)).length || 0}</span>
                          <span className="utc-metric-label">Lớp học phần</span>
                        </div>
                        <div className="utc-metric-item">
                          <span className="utc-metric-icon">📋</span>
                          <span className="utc-metric-value">{batch.project_count || 0}</span>
                          <span className="utc-metric-label">Đề tài đồ án</span>
                        </div>
                      </div>

                      <div className="utc-batch-card-footer archive-footer">
                        <span className="utc-archive-hint">📄 Bấm xem hồ sơ lưu trữ</span>
                        <button
                          type="button"
                          onClick={(e) => handleReopenBatch(batch.id, e)}
                          className="utc-btn-reopen-batch"
                          title="Mở lại đợt đồ án vào danh sách hoạt động"
                        >
                          <RotateCcw size={13} /> <span>Mở lại đợt</span>
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {/* Selected Batch Details for Archived */}
            {selectedBatchId && (
              <div className="utc-classes-section">
                <div className="utc-classes-header">
                  <div>
                    <h4>Hồ sơ Lưu Trữ Đợt ĐATN: #{selectedBatchId} - {currBatch?.batch_name}</h4>
                    <span className="utc-classes-subtitle">Tra cứu danh sách sinh viên &amp; các lớp học phần trong đợt đã lưu trữ</span>
                  </div>
                </div>

                <div className="utc-batch-subtabs">
                  <button
                    type="button"
                    className={`utc-batch-subtab-btn ${batchDetailTab === 'students' ? 'active' : ''}`}
                    onClick={() => setBatchDetailTab('students')}
                  >
                    <GraduationCap size={16} />
                    <span>Danh Sách Sinh Viên Lưu Trữ</span>
                    <span className="utc-batch-subtab-badge">{students.length}</span>
                  </button>
                  <button
                    type="button"
                    className={`utc-batch-subtab-btn ${batchDetailTab === 'classes' ? 'active' : ''}`}
                    onClick={() => setBatchDetailTab('classes')}
                  >
                    <School size={16} />
                    <span>Danh Sách Lớp Học Phần</span>
                    <span className="utc-batch-subtab-badge">{currentBatchClasses.length}</span>
                  </button>
                </div>

                {/* Subtab Content: Students */}
                {batchDetailTab === 'students' && (
                  <div className="utc-students-pane">
                    <div className="utc-student-search-bar">
                      <div className="utc-search-field">
                        <span className="utc-search-field-icon">
                          <Search size={16} />
                        </span>
                        <input
                          type="text"
                          placeholder="Tìm kiếm sinh viên theo MSSV, Họ tên, Lớp..."
                          value={studentSearch}
                          onChange={(e) => setStudentSearch(e.target.value)}
                          className="utc-search-input"
                        />
                        {studentSearch && (
                          <button
                            type="button"
                            className="utc-search-clear-btn"
                            onClick={() => setStudentSearch('')}
                            aria-label="Xóa từ khóa"
                          >
                            <X size={14} />
                          </button>
                        )}
                      </div>
                      <span style={{ fontSize: '0.85rem', color: '#64748b' }}>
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
                                  <td className="font-bold font-mono text-blue-700">{prof.registration_no || st.username}</td>
                                  <td className="font-semibold">{fullName}</td>
                                  <td>
                                    <span className={`utc-badge-edu ${prof.education_program === 'ENGINEER' ? 'edu-ks' : 'edu-cn'}`}>
                                      {prof.education_program === 'ENGINEER' ? 'Kỹ sư' : 'Cử nhân'}
                                    </span>
                                  </td>
                                  <td>{className}</td>
                                  <td className="text-muted">{st.email || '—'}</td>
                                  <td>
                                    <span className="utc-pill pill-gray">
                                      <Lock size={12} /> Đã lưu trữ
                                    </span>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}

                {/* Subtab Content: Classes */}
                {batchDetailTab === 'classes' && (
                  <div className="utc-classes-pane">
                    {(!currentBatchClasses || currentBatchClasses.length === 0) ? (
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
                            {currentBatchClasses.map((cls, idx) => (
                              <tr key={cls.id}>
                                <td className="text-center text-muted font-bold">{idx + 1}</td>
                                <td className="font-bold font-mono">{cls.class_code}</td>
                                <td className="font-semibold">{cls.class_name}</td>
                                <td>
                                  <span className={`utc-badge-edu ${cls.education_program === 'ENGINEER' ? 'edu-ks' : cls.education_program === 'BOTH' ? 'edu-both' : 'edu-cn'}`}>
                                    {cls.education_program === 'ENGINEER' ? 'Kỹ sư' : cls.education_program === 'BOTH' ? 'Cử nhân & Kỹ sư' : 'Cử nhân'}
                                  </span>
                                </td>
                                <td>{cls.class_group || '—'}</td>
                                <td className="text-center font-bold text-blue-600">{cls.student_count || 0} sinh viên</td>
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
          </>
        )}

        {/* TAB 2: DEPARTMENTS */}
        {activeTab === 'departments' && (() => {
          const filteredDepartments = departments.filter((d) => {
            if (!deptSearch.trim()) return true;
            const q = deptSearch.toLowerCase().trim();
            const formatted = formatDeptName(d.code, d.name).toLowerCase();
            const matchesDept = (d.name || '').toLowerCase().includes(q) || (d.code || '').toLowerCase().includes(q) || (d.description || '').toLowerCase().includes(q) || formatted.includes(q);
            if (matchesDept) return true;
            const sups = getSupervisorsForDept(d);
            return sups.some((s) => (s.user_full_name || s.username || '').toLowerCase().includes(q) || (s.supervisor_id || '').toLowerCase().includes(q));
          });

          const totalAssignedSupervisors = departments.reduce((sum, d) => sum + (d.supervisor_count || getSupervisorsForDept(d).length), 0);
          const pgsTotal = supervisors.filter(s => {
            const t = (s.academic_title || '').toUpperCase();
            return t.includes('PGS') || t.includes('GS');
          }).length;
          const tsTotal = supervisors.filter(s => {
            const t = (s.academic_title || '').toUpperCase();
            return t.includes('TS') && !t.includes('PGS') && !t.includes('GS');
          }).length;
          const thsTotal = supervisors.filter(s => (s.academic_title || '').toUpperCase().includes('THS')).length;
          const sortedDepts = [...departments].sort((a, b) => (b.supervisor_count || getSupervisorsForDept(b).length) - (a.supervisor_count || getSupervisorsForDept(a).length));
          const largestDept = sortedDepts[0];

          return (
            <div className="utc-dept-section">
              {/* Header bar */}
              <div className="utc-batches-header-bar">
                <div className="utc-batches-header-info">
                  <h3>Thiết Lập Quan Hệ Khoa – Bộ Môn – Giảng Viên (Bước 6)</h3>
                  <p>Quản lý các bộ môn chuyên môn trực thuộc Khoa CNTT phục vụ phân chia đề tài &amp; hội đồng</p>
                </div>
                <div className="utc-dept-actions">
                  <button
                    type="button"
                    onClick={() => {
                      fetchDepartments();
                      fetchSupervisors();
                      notify.info('Đã cập nhật và đồng bộ dữ liệu bộ môn!');
                    }}
                    className="utc-btn-cancel"
                    title="Tải lại danh sách bộ môn & giảng viên"
                  >
                    <RefreshCw size={15} />
                    <span>Làm Mới</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowDeptModal(true)}
                    className="utc-btn-primary"
                  >
                    <Plus size={16} />
                    <span>Thêm Bộ Môn Mới</span>
                  </button>
                </div>
              </div>

              {/* Overview Banner KPIs */}
              <div className="utc-dept-overview-banner">
                <div className="utc-dept-kpi-card">
                  <div className="utc-dept-kpi-icon kpi-blue">🏢</div>
                  <div className="utc-dept-kpi-info">
                    <span className="utc-dept-kpi-label">Tổng Số Bộ Môn</span>
                    <span className="utc-dept-kpi-val">{departments.length}</span>
                    <span className="utc-dept-kpi-sub">Trực thuộc Khoa CNTT</span>
                  </div>
                </div>

                <div className="utc-dept-kpi-card">
                  <div className="utc-dept-kpi-icon kpi-emerald">👨‍🏫</div>
                  <div className="utc-dept-kpi-info">
                    <span className="utc-dept-kpi-label">Giảng Viên Đã Gán</span>
                    <span className="utc-dept-kpi-val">{totalAssignedSupervisors}</span>
                    <span className="utc-dept-kpi-sub">Trên tổng số {supervisors.length} GV toàn khoa</span>
                  </div>
                </div>

                <div className="utc-dept-kpi-card">
                  <div className="utc-dept-kpi-icon kpi-purple">🎓</div>
                  <div className="utc-dept-kpi-info">
                    <span className="utc-dept-kpi-label">Cơ Cấu Học Vị GV</span>
                    <span className="utc-dept-kpi-val" style={{ fontSize: '1.15rem' }}>
                      {pgsTotal} PGS • {tsTotal} TS
                    </span>
                    <span className="utc-dept-kpi-sub">
                      và {thsTotal} ThS đang giảng dạy
                    </span>
                  </div>
                </div>

                <div className="utc-dept-kpi-card">
                  <div className="utc-dept-kpi-icon kpi-amber">⚡</div>
                  <div className="utc-dept-kpi-info">
                    <span className="utc-dept-kpi-label">Bộ Môn Lớn Nhất</span>
                    <span className="utc-dept-kpi-val" style={{ fontSize: '1.25rem' }}>
                      {largestDept ? `${largestDept.code} (${largestDept.supervisor_count || getSupervisorsForDept(largestDept).length} GV)` : '---'}
                    </span>
                    <span className="utc-dept-kpi-sub">Quy mô nhân sự lớn nhất</span>
                  </div>
                </div>
              </div>

              {/* Toolbar */}
              <div className="utc-dept-toolbar">
                <div className="utc-dept-search-box">
                  <span className="utc-dept-search-icon">🔍</span>
                  <input
                    type="text"
                    placeholder="Tìm kiếm bộ môn theo tên, mã viết tắt, mô tả hoặc giảng viên..."
                    value={deptSearch}
                    onChange={(e) => setDeptSearch(e.target.value)}
                  />
                </div>
                <div style={{ fontSize: '0.84rem', color: '#64748b', fontWeight: 600 }}>
                  Hiển thị {filteredDepartments.length} / {departments.length} Bộ Môn
                </div>
              </div>

              {/* Department Cards Grid */}
              <div className="utc-dept-grid">
                {filteredDepartments.length === 0 ? (
                  <div className="utc-empty-box" style={{ gridColumn: '1 / -1' }}>
                    {deptSearch.trim()
                      ? `Không tìm thấy bộ môn nào khớp với từ khóa "${deptSearch}".`
                      : 'Chưa có bộ môn nào. Hãy bấm "Thêm Bộ Môn Mới" ở trên để khởi tạo.'}
                  </div>
                ) : (
                  filteredDepartments.map((dept) => {
                    const deptSupervisors = getSupervisorsForDept(dept);
                    const supCount = dept.supervisor_count || deptSupervisors.length;
                    const theme = getDeptColorTheme(dept.code);
                    const formattedName = formatDeptName(dept.code, dept.name);

                    // Count academic ranks
                    const pgsCount = deptSupervisors.filter(s => {
                      const t = (s.academic_title || '').toUpperCase();
                      return t.includes('PGS') || t.includes('GS');
                    }).length;
                    const tsCount = deptSupervisors.filter(s => {
                      const t = (s.academic_title || '').toUpperCase();
                      return t.includes('TS') && !t.includes('PGS') && !t.includes('GS');
                    }).length;
                    const thsCount = deptSupervisors.filter(s => (s.academic_title || '').toUpperCase().includes('THS')).length;

                    return (
                      <div key={dept.id} className="utc-dept-card">
                        {/* Top Accent Stripe */}
                        <div
                          className="utc-dept-accent-stripe"
                          style={{ background: theme.accentBorder }}
                        />

                        <div className="utc-dept-card-body">
                          {/* Header: Code & Lecturer count */}
                          <div className="utc-dept-head">
                            <span className={`utc-dept-code ${theme.badgeClass}`}>
                              <span>{theme.icon}</span>
                              <span>{dept.code}</span>
                            </span>
                            <span className={`utc-dept-count ${supCount > 0 ? 'pill-has-lecturers' : 'pill-no-lecturers'}`}>
                              <span>👨‍🏫</span>
                              <span>{supCount} Giảng viên</span>
                            </span>
                          </div>

                          {/* Title & Subtitle */}
                          <h4 className="utc-dept-title-text" title={formattedName}>
                            {formattedName}
                          </h4>
                          <div className="utc-dept-subtitle">
                            <span>🏛️</span> Khoa CNTT - UTC
                          </div>

                          {/* Description */}
                          <p className="utc-dept-desc-text" title={dept.description || 'Chuyên ngành kỹ thuật thuộc Khoa CNTT UTC.'}>
                            {dept.description || 'Chuyên ngành kỹ thuật và hướng nghiên cứu chuyên sâu thuộc Khoa CNTT UTC.'}
                          </p>

                          {/* Preview row: Lecturer avatars + Ranks */}
                          <div className="utc-dept-preview-row">
                            <div className="utc-dept-avatar-stack">
                              {deptSupervisors.slice(0, 4).map((s, idx) => {
                                const title = s.academic_title || 'GV';
                                const name = s.user_full_name || s.username || '';
                                const initial = name.split(' ').pop()?.[0] || 'G';
                                const colors = ['#0284c7', '#7c3aed', '#059669', '#d97706'];
                                return (
                                  <div
                                    key={s.id || idx}
                                    className="utc-dept-avatar-chip"
                                    style={{ background: colors[idx % colors.length] }}
                                    title={`${title} ${name}`}
                                  >
                                    {initial}
                                  </div>
                                );
                              })}
                              {deptSupervisors.length > 4 && (
                                <div className="utc-dept-avatar-more">
                                  +{deptSupervisors.length - 4}
                                </div>
                              )}
                              {deptSupervisors.length === 0 && (
                                <span style={{ fontSize: '0.74rem', color: '#94a3b8', fontStyle: 'italic' }}>
                                  Chưa có GV
                                </span>
                              )}
                            </div>

                            <div className="utc-dept-rank-chips">
                              {pgsCount > 0 && <span className="utc-dept-rank-chip" style={{ background: '#fef3c7', color: '#92400e' }}>PGS: {pgsCount}</span>}
                              {tsCount > 0 && <span className="utc-dept-rank-chip" style={{ background: '#e0f2fe', color: '#0369a1' }}>TS: {tsCount}</span>}
                              {thsCount > 0 && <span className="utc-dept-rank-chip" style={{ background: '#ecfdf5', color: '#047857' }}>ThS: {thsCount}</span>}
                            </div>
                          </div>
                        </div>

                        {/* Card Footer Actions */}
                        <div className="utc-dept-card-footer">
                          <button
                            type="button"
                            className="utc-btn-view-supervisors"
                            onClick={() => {
                              setSelectedDeptForSupervisors(dept);
                              setDeptSupervisorSearch('');
                              setDeptSupervisorTitleFilter('ALL');
                            }}
                          >
                            <span>👥</span>
                            <span>Xem Danh Sách Giảng Viên</span>
                            <span>→</span>
                          </button>

                          <button
                            type="button"
                            className="utc-dept-icon-btn"
                            onClick={(e) => handleOpenAssignSupervisor(dept, e)}
                            title="Gán thêm giảng viên vào bộ môn này"
                          >
                            ➕
                          </button>

                          <button
                            type="button"
                            className="utc-dept-icon-btn"
                            onClick={(e) => handleOpenEditDept(dept, e)}
                            title="Chỉnh sửa thông tin bộ môn"
                          >
                            ✏️
                          </button>

                          <button
                            type="button"
                            className="utc-dept-icon-btn danger"
                            onClick={(e) => handleDeleteDept(dept, e)}
                            title="Xóa bộ môn"
                          >
                            🗑️
                          </button>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          );
        })()}

        {/* TAB 3: SUPERVISORS */}
        {activeTab === 'supervisors' && (
          <div className="utc-sup-section">
            <div className="utc-batches-header-bar">
              <div className="utc-batches-header-info">
                <h3>Cập Nhật Hướng Nghiên Cứu, Học Vị & Hệ Số Capacity GV (Bước 7)</h3>
                <p>Khoa thiết lập học vị (GS/PGS/TS/ThS), hệ số định mức và bộ môn chuyên môn cho từng giảng viên</p>
              </div>
            </div>

            <div className="utc-classes-table-wrapper">
              <table className="m-stagger utc-classes-table">
                <thead>
                  <tr>
                    <th>Mã GV</th>
                    <th>Họ và Tên Giảng Viên</th>
                    <th>Học Vị / Chức Danh</th>
                    <th>Bộ Môn</th>
                    <th>Chuyên Ngành</th>
                    <th>Hệ Số Capacity</th>
                    <th>Hướng Nghiên Cứu</th>
                    <th>Hành Động</th>
                  </tr>
                </thead>
                <tbody>
                  {supervisors.map((s) => {
                    const sanitizedTitleClass = (s.academic_title || '').toLowerCase().replace(/[^a-z0-9]/g, '');
                    const areas = Array.isArray((s as any).topic_areas) ? (s as any).topic_areas : [];
                    return (
                    <tr key={s.id}>
                      <td className="font-bold font-mono">{s.supervisor_id || s.username}</td>
                      <td className="font-semibold">{s.user_full_name}</td>
                      <td>
                        <span className={`utc-title-badge title-${sanitizedTitleClass}`}>
                          {s.academic_title || 'ThS'}
                        </span>
                      </td>
                      <td>{formatDepartmentName(s.department_name, s.department_code)}</td>
                      <td style={{ maxWidth: '260px' }}>
                        {areas.length ? (
                          areas.map((t: any, idx: number) => {
                            const label = typeof t === 'string' ? t : (t?.name || t?.code || '');
                            const key = typeof t === 'string' ? `${t}-${idx}` : (t?.id ?? idx);
                            if (!label) return null;
                            return (
                              <span
                                key={key}
                                style={{
                                  display: 'inline-block',
                                  margin: '2px 3px 2px 0',
                                  padding: '2px 8px',
                                  borderRadius: '999px',
                                  fontSize: '0.72rem',
                                  fontWeight: 600,
                                  background: '#e0f2fe',
                                  color: '#075985',
                                  border: '1px solid #bae6fd',
                                }}
                              >
                                {label}
                              </span>
                            );
                          })
                        ) : (
                          <span style={{ color: '#94a3b8', fontSize: '0.78rem' }}>Chưa gán</span>
                        )}
                      </td>
                      <td className="text-center font-bold text-emerald-600">x{s.academic_rank_multiplier || 1.0}</td>
                      <td style={{ maxWidth: '250px' }}>{s.research_interest || 'Chưa cập nhật'}</td>
                      <td>
                        <button type="button" onClick={() => handleOpenEditSupervisor(s)} className="utc-btn-sm-edit">
                          <Pencil size={13} />
                          <span>Chỉnh sửa</span>
                        </button>
                      </td>
                    </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* MODAL: SELECT SUPERVISORS FOR THE CURRENT BATCH */}
        {showSupervisorPicker && selectedBatchId && (() => {
          const q = supervisorPickerSearch.trim().toLowerCase();
          const filteredPickerSupervisors = supervisors.filter((sup) => {
            if (supervisorPickerDept !== 'ALL') {
              const deptCode = (sup.department_code || '').toUpperCase();
              const deptId = String(sup.department_obj || '');
              if (deptCode !== supervisorPickerDept && deptId !== supervisorPickerDept) return false;
            }
            if (!q) return true;
            return (
              (sup.user_full_name || sup.username || '').toLowerCase().includes(q) ||
              (sup.supervisor_id || '').toLowerCase().includes(q) ||
              (sup.department_name || '').toLowerCase().includes(q)
            );
          });
          return (
          <div
            className="utc-modal-backdrop"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget && !savingSupervisors) setShowSupervisorPicker(false);
            }}
          >
            <div className="utc-modal-card" style={{ maxWidth: '760px', maxHeight: '88dvh' }}>
              <div className="utc-modal-head">
                <div>
                  <h4>Chọn Giảng Viên Vào Đợt ĐATN</h4>
                  <p className="utc-classes-subtitle">
                    {currBatch?.batch_code} — {currBatch?.batch_name}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setShowSupervisorPicker(false)}
                  className="utc-btn-close"
                  aria-label="Đóng"
                >
                  <X size={18} />
                </button>
              </div>
              <div className="utc-modal-body" style={{ padding: '1rem 1.25rem' }}>
                {supervisors.length > 0 && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem', marginBottom: '0.25rem' }}>
                    <div style={{ display: 'flex', gap: '0.65rem', flexWrap: 'wrap' }}>
                      <div className="utc-search-field" style={{ flex: '1 1 240px', maxWidth: 'none' }}>
                        <span className="utc-search-field-icon">
                          <Search size={15} />
                        </span>
                        <input
                          type="text"
                          placeholder="Tìm giảng viên theo tên, mã GV..."
                          value={supervisorPickerSearch}
                          onChange={(e) => setSupervisorPickerSearch(e.target.value)}
                          className="utc-search-input"
                        />
                        {supervisorPickerSearch && (
                          <button
                            type="button"
                            className="utc-search-clear-btn"
                            onClick={() => setSupervisorPickerSearch('')}
                            aria-label="Xóa tìm kiếm"
                          >
                            <X size={13} />
                          </button>
                        )}
                      </div>
                      <select
                        className="utc-batch-dropdown"
                        value={supervisorPickerDept}
                        onChange={(e) => setSupervisorPickerDept(e.target.value)}
                      >
                        <option value="ALL">Tất cả bộ môn</option>
                        {departments.map((d) => (
                          <option key={d.id} value={d.code}>{formatDeptName(d.code, d.name)} ({d.code})</option>
                        ))}
                      </select>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                      <span style={{ color: '#64748b', fontSize: '0.84rem', fontWeight: 600 }}>
                        {selectedSupervisorIds.length}/{supervisors.length} giảng viên đã chọn
                      </span>
                      <button
                        type="button"
                        className="utc-btn-outline utc-btn-sm"
                        onClick={() => {
                          const allSelected = selectedSupervisorIds.length === supervisors.length;
                          setSelectedSupervisorIds(allSelected ? [] : supervisors.map((supervisor) => supervisor.id));
                        }}
                      >
                        {selectedSupervisorIds.length === supervisors.length
                          ? 'Bỏ chọn tất cả'
                          : 'Chọn tất cả giảng viên'}
                      </button>
                    </div>
                  </div>
                )}
                {filteredPickerSupervisors.length === 0 ? (
                  <div className="utc-empty-box">
                    {supervisors.length === 0
                      ? 'Chưa có giảng viên đang hoạt động để lựa chọn.'
                      : 'Không tìm thấy giảng viên phù hợp với bộ lọc.'}
                  </div>
                ) : (
                  <div style={{ display: 'grid', gap: '0.55rem' }}>
                    {filteredPickerSupervisors.map((supervisor) => {
                      const checked = selectedSupervisorIds.includes(supervisor.id);
                      return (
                        <label
                          key={supervisor.id}
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            gap: '0.75rem',
                            padding: '0.7rem 0.95rem',
                            border: `1px solid ${checked ? '#38bdf8' : '#e2e8f0'}`,
                            borderRadius: '10px',
                            background: checked ? '#f0f9ff' : '#fff',
                            cursor: 'pointer',
                            transition: 'all 0.15s ease',
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() =>
                              setSelectedSupervisorIds((current) =>
                                checked
                                  ? current.filter((id) => id !== supervisor.id)
                                  : [...current, supervisor.id]
                              )
                            }
                            style={{ width: '18px', height: '18px', cursor: 'pointer', accentColor: '#0284c7' }}
                          />
                          <div style={{ flex: 1, minWidth: 0 }}>
                            <div style={{ fontWeight: 700, fontSize: '0.92rem', color: '#0f172a' }}>
                              {supervisor.academic_title ? `${supervisor.academic_title} ` : ''}
                              {supervisor.user_full_name || supervisor.username}
                            </div>
                            <div style={{ color: '#64748b', fontSize: '0.8rem', marginTop: '0.15rem' }}>
                              {supervisor.supervisor_id} · {formatDepartmentName(supervisor.department_name, supervisor.department_code)}
                            </div>
                          </div>
                        </label>
                      );
                    })}
                  </div>
                )}
              </div>
              <div className="utc-modal-foot">
                <span style={{ marginRight: 'auto', color: '#475569', fontWeight: 600, fontSize: '0.86rem' }}>
                  Đã chọn: <strong style={{ color: '#0284c7' }}>{selectedSupervisorIds.length}</strong> giảng viên
                </span>
                <button type="button" onClick={() => setShowSupervisorPicker(false)} className="utc-btn-cancel" disabled={savingSupervisors}>
                  Hủy
                </button>
                <button
                  type="button"
                  onClick={handleSaveBatchSupervisors}
                  className="utc-btn-primary"
                  disabled={savingSupervisors || selectedSupervisorIds.length === 0}
                  style={{ minWidth: '170px' }}
                >
                  {savingSupervisors ? <><span className="m-spinner" aria-hidden="true" /> Đang lưu...</> : 'Lưu Giảng Viên Vào Đợt'}
                </button>
              </div>
            </div>
          </div>
          );
        })()}

        {/* MODAL 1: CREATE BATCH */}
        {showCreateModal && (
          <div
            className="utc-modal-backdrop"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget && !creatingBatch) setShowCreateModal(false);
            }}
          >
            <div className="utc-modal-card">
              <div className="utc-modal-head">
                <h4>Tạo Đợt Đồ Án Tốt Nghiệp Mới</h4>
                <button
                  type="button"
                  onClick={() => setShowCreateModal(false)}
                  className="utc-btn-close"
                  disabled={creatingBatch}
                  aria-label="Đóng"
                >
                  <X size={18} />
                </button>
              </div>
              <form onSubmit={handleCreateBatch}>
                <div className="utc-modal-body">
                  <div className="utc-form-group">
                    <label>Mã Đợt Đồ Án (Batch Code):</label>
                    <input
                      type="text"
                      required
                      placeholder="VD: 2026-DOT1-CNTT"
                      value={newBatchCode}
                      onChange={(e) => setNewBatchCode(e.target.value)}
                      className="utc-input"
                    />
                  </div>

                  <div className="utc-form-group">
                    <label>Tên Đợt Đồ Án:</label>
                    <input
                      type="text"
                      required
                      placeholder="VD: Đồ án tốt nghiệp Học kỳ 2 Năm 2025-2026"
                      value={newBatchName}
                      onChange={(e) => setNewBatchName(e.target.value)}
                      className="utc-input"
                    />
                  </div>

                  <div className="utc-form-group">
                    <label>Chương Trình Đào Tạo (Nút quyết định quy trình):</label>
                    <div className="utc-radio-group">
                      <label className={`utc-radio-card ${newProgramType === 'BACHELOR' ? 'active' : ''}`}>
                        <input
                          type="radio"
                          name="prog"
                          value="BACHELOR"
                          checked={newProgramType === 'BACHELOR'}
                          onChange={() => setNewProgramType('BACHELOR')}
                        />
                        <div>
                          <strong>Cử Nhân (Bachelor)</strong>
                          <p>Quy chuẩn đồ án cử nhân, không bắt buộc GVHD học vị TS.</p>
                        </div>
                      </label>

                      <label className={`utc-radio-card ${newProgramType === 'ENGINEER' ? 'active' : ''}`}>
                        <input
                          type="radio"
                          name="prog"
                          value="ENGINEER"
                          checked={newProgramType === 'ENGINEER'}
                          onChange={() => setNewProgramType('ENGINEER')}
                        />
                        <div>
                          <strong>Kỹ Sư (Engineer)</strong>
                          <p>Ràng buộc cứng: GVHD bắt buộc phải đạt học vị Tiến sĩ (TS) trở lên.</p>
                        </div>
                      </label>

                      <label className={`utc-radio-card ${newProgramType === 'BOTH' ? 'active' : ''}`}>
                        <input
                          type="radio"
                          name="prog"
                          value="BOTH"
                          checked={newProgramType === 'BOTH'}
                          onChange={() => setNewProgramType('BOTH')}
                        />
                        <div>
                          <strong>Cả Hai (Hỗn hợp)</strong>
                          <p>Kiểm tra ràng buộc theo từng lớp học phần của sinh viên.</p>
                        </div>
                      </label>
                    </div>
                  </div>

                  <div className="utc-create-batch-date-grid">
                    <div className="utc-form-group">
                      <label>Ngày Bắt Đầu (*):</label>
                      <input
                        type="date"
                        required
                        min={todayDateInput()}
                        value={newStartDate}
                        onChange={(e) => {
                          const start = e.target.value;
                          setNewStartDate(start);
                          const minimumEnd = addDaysToDateInput(start, 50);
                          if (minimumEnd && (!newEndDate || newEndDate < minimumEnd)) {
                            setNewEndDate(minimumEnd);
                          }
                        }}
                        className="utc-input"
                      />
                    </div>
                    <div className="utc-form-group">
                      <label>Ngày Kết Thúc Dự Kiến (*):</label>
                      <input
                        type="date"
                        required
                        min={newStartDate ? addDaysToDateInput(newStartDate, 50) : todayDateInput()}
                        value={newEndDate}
                        onChange={(e) => setNewEndDate(e.target.value)}
                        className="utc-input"
                      />
                      <small className="utc-date-help-text">
                        Tối thiểu 50 ngày sau ngày bắt đầu.
                      </small>
                    </div>
                  </div>
                </div>

                <div className="utc-modal-foot">
                  <button type="button" onClick={() => setShowCreateModal(false)} className="utc-btn-cancel" disabled={creatingBatch}>
                    Hủy
                  </button>
                  <button type="submit" className="utc-btn-primary" disabled={creatingBatch}>
                    {creatingBatch ? <><span className="m-spinner" aria-hidden="true" /> Đang tạo...</> : 'Khởi Tạo Đợt'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* MODAL 1B: EDIT BATCH */}
        {editingBatch && (
          <div
            className="utc-modal-backdrop"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget && !editBatchSaving) setEditingBatch(null);
            }}
          >
            <div className="utc-modal-card">
              <div className="utc-modal-head">
                <h4>Chỉnh Sửa Đợt Đồ Án: {editingBatch.batch_code}</h4>
                <button
                  type="button"
                  onClick={() => setEditingBatch(null)}
                  className="utc-btn-close"
                  disabled={editBatchSaving}
                  aria-label="Đóng"
                >
                  <X size={18} />
                </button>
              </div>
              <form onSubmit={handleSaveEditBatch}>
                <div className="utc-modal-body">
                  <div className="utc-form-group">
                    <label>Mã Đợt Đồ Án:</label>
                    <input
                      type="text"
                      required
                      value={editBatchCode}
                      onChange={(e) => setEditBatchCode(e.target.value)}
                      className="utc-input"
                    />
                  </div>
                  <div className="utc-form-group">
                    <label>Tên Đợt Đồ Án:</label>
                    <input
                      type="text"
                      required
                      value={editBatchName}
                      onChange={(e) => setEditBatchName(e.target.value)}
                      className="utc-input"
                    />
                  </div>
                  <div className="utc-form-group">
                    <label>Chương Trình Đào Tạo:</label>
                    <select
                      value={editProgramType}
                      onChange={(e) => setEditProgramType(e.target.value as 'BACHELOR' | 'ENGINEER' | 'BOTH')}
                      className="utc-input"
                    >
                      <option value="BACHELOR">Cử nhân (Bachelor)</option>
                      <option value="ENGINEER">Kỹ sư (Engineer)</option>
                      <option value="BOTH">Cả Cử nhân &amp; Kỹ sư</option>
                    </select>
                  </div>
                  <div className="utc-create-batch-date-grid">
                    <div className="utc-form-group">
                      <label>Ngày Bắt Đầu:</label>
                      <input
                        type="date"
                        value={editStartDate}
                        onChange={(e) => setEditStartDate(e.target.value)}
                        className="utc-input"
                      />
                    </div>
                    <div className="utc-form-group">
                      <label>Ngày Kết Thúc:</label>
                      <input
                        type="date"
                        min={editStartDate ? addDaysToDateInput(editStartDate, 50) : undefined}
                        value={editEndDate}
                        onChange={(e) => setEditEndDate(e.target.value)}
                        className="utc-input"
                      />
                    </div>
                  </div>
                </div>
                <div className="utc-modal-foot">
                  <button type="button" onClick={() => setEditingBatch(null)} className="utc-btn-cancel" disabled={editBatchSaving}>
                    Hủy
                  </button>
                  <button type="submit" disabled={editBatchSaving} className="utc-btn-primary">
                    {editBatchSaving ? <><span className="m-spinner" aria-hidden="true" /> Đang lưu...</> : <><Save size={15} /> Lưu Thay Đổi</>}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* MODAL 2: IMPORT EXCEL */}
        {showImportModal && (
          <div
            className="utc-modal-backdrop"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget && !importing) {
                setShowImportModal(false);
                setImportFile(null);
                setImportResult(null);
              }
            }}
          >
            <div className="utc-modal-card" style={{ maxHeight: '88dvh' }}>
              <div className="utc-modal-head">
                <h4>Import Danh Sách Sinh Viên Theo File Excel UTC</h4>
                <button
                  type="button"
                  onClick={() => {
                    setShowImportModal(false);
                    setImportFile(null);
                    setImportResult(null);
                  }}
                  className="utc-btn-close"
                  disabled={importing}
                  aria-label="Đóng"
                >
                  <X size={18} />
                </button>
              </div>
              <form onSubmit={handleImportExcel}>
                <div className="utc-modal-body" style={{ gap: '0.85rem' }}>
                  <div className="utc-form-group">
                    <label>Chọn Đợt Đồ Án áp dụng:</label>
                    <select
                      className="utc-input"
                      value={selectedBatchId || ''}
                      onChange={(e) => setSelectedBatchId(Number(e.target.value))}
                      required
                    >
                      <option value="">-- Chọn đợt đang mở --</option>
                      {activeBatches.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.batch_code} - {b.batch_name} ({b.program_type})
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="utc-form-group">
                    <label>Chọn File Excel (.xlsx):</label>
                    <input
                      type="file"
                      accept=".xlsx, .xls"
                      required
                      onChange={(e) => setImportFile(e.target.files ? e.target.files[0] : null)}
                      className="utc-input"
                    />
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '0.25rem', flexWrap: 'wrap', gap: '0.35rem' }}>
                      <small>
                        Hỗ trợ file xuất từ Cổng UTC hoặc nút &quot;Export Sinh Viên&quot;.
                      </small>
                      <button
                        type="button"
                        onClick={handleDownloadSampleRoster}
                        className="utc-btn-outline utc-btn-sm"
                      >
                        <Download size={13} />
                        <span>Tải file mẫu test (216 SV)</span>
                      </button>
                    </div>
                  </div>

                  {/* Cơ chế thiết lập mật khẩu tự động cho SV vừa import */}
                  <div className="utc-form-group">
                    <label>Mật khẩu đăng nhập cho sinh viên vừa import:</label>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
                      <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', cursor: 'pointer', fontSize: '0.84rem', fontWeight: 500 }}>
                        <input
                          type="radio"
                          name="importPwdStrategy"
                          checked={importPasswordStrategy === 'FIXED'}
                          onChange={() => setImportPasswordStrategy('FIXED')}
                        />
                        <span>
                          <strong>Mật khẩu chung cố định (Khuyến nghị)</strong>
                          <small style={{ display: 'inline', color: '#64748b', marginLeft: '0.4rem' }}>
                            (VD: <code>Password@123</code>)
                          </small>
                        </span>
                      </label>
                      {importPasswordStrategy === 'FIXED' && (
                        <input
                          type="text"
                          className="utc-input"
                          value={importFixedPassword}
                          onChange={(e) => setImportFixedPassword(e.target.value)}
                          placeholder="Password@123"
                          style={{ marginLeft: '1.25rem', width: 'calc(100% - 1.25rem)' }}
                        />
                      )}
                      <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', cursor: 'pointer', fontSize: '0.84rem', fontWeight: 500 }}>
                        <input
                          type="radio"
                          name="importPwdStrategy"
                          checked={importPasswordStrategy === 'MSSV'}
                          onChange={() => setImportPasswordStrategy('MSSV')}
                        />
                        <span>
                          <strong>Mật khẩu = Mã sinh viên (MSSV)</strong>
                        </span>
                      </label>
                      <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', cursor: 'pointer', fontSize: '0.84rem', fontWeight: 500 }}>
                        <input
                          type="radio"
                          name="importPwdStrategy"
                          checked={importPasswordStrategy === 'RANDOM'}
                          onChange={() => setImportPasswordStrategy('RANDOM')}
                        />
                        <span>
                          <strong>Mật khẩu ngẫu nhiên cho từng sinh viên</strong>
                        </span>
                      </label>
                    </div>
                  </div>

                  {importResult && importResult.success === false ? (
                    <div className="utc-alert-box" style={{ background: '#fef2f2', border: '1px solid #fecaca' }}>
                      <strong style={{ color: '#b91c1c', fontSize: '0.85rem', display: 'block', marginBottom: '0.25rem' }}>
                        Không thể import danh sách:
                      </strong>
                      <div style={{ color: '#991b1b', fontSize: '0.82rem', lineHeight: 1.45 }}>
                        {importResult.detail || importResult.error || 'Dữ liệu file Excel không phù hợp với cấu hình đợt đồ án.'}
                      </div>
                    </div>
                  ) : importResult && (
                    <div className="utc-alert-box" style={{ background: '#ecfdf5', border: '1px solid #a7f3d0' }}>
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.35rem' }}>
                        <strong style={{ color: '#065f46', fontSize: '0.85rem' }}>Kết quả import Excel:</strong>
                        <div style={{ display: 'flex', gap: '0.6rem', fontSize: '0.8rem', flexWrap: 'wrap' }}>
                          <span>Tổng: <strong>{importResult.total}</strong></span>
                          <span style={{ color: '#059669' }}>Mới: <strong>{importResult.created}</strong></span>
                          <span style={{ color: '#2563eb' }}>Cập nhật: <strong>{importResult.updated}</strong></span>
                          {importResult.skipped > 0 && <span style={{ color: '#d97706' }}>Bỏ qua: <strong>{importResult.skipped}</strong></span>}
                        </div>
                      </div>
                      {importResult.errors && importResult.errors.length > 0 && (
                        <div style={{ marginTop: '0.4rem', maxHeight: '85px', overflowY: 'auto', background: '#fffbeb', border: '1px solid #fde68a', borderRadius: 6, padding: '0.4rem', fontSize: '0.76rem', color: '#92400e' }}>
                          <strong>Chi tiết cảnh báo ({importResult.errors.length}):</strong>
                          <ul style={{ margin: '0.2rem 0 0 1rem', padding: 0 }}>
                            {importResult.errors.slice(0, 10).map((errItem: string, idx: number) => (
                              <li key={idx}>{errItem}</li>
                            ))}
                            {importResult.errors.length > 10 && <li>...và {importResult.errors.length - 10} dòng khác</li>}
                          </ul>
                        </div>
                      )}
                      {importResult.created_accounts && importResult.created_accounts.length > 0 && (
                        <div style={{ marginTop: '0.45rem', maxHeight: '110px', overflow: 'auto', background: '#f0f9ff', border: '1px solid #bae6fd', borderRadius: 6, padding: '0.4rem', fontSize: '0.76rem' }}>
                          <strong style={{ color: '#075985', fontSize: '0.76rem' }}>Tài khoản đăng nhập đã tạo ({importResult.created_accounts.length}):</strong>
                          <table style={{ width: '100%', borderCollapse: 'collapse', marginTop: '0.25rem' }}>
                            <thead>
                              <tr style={{ background: '#e0f2fe', color: '#075985', position: 'sticky', top: 0 }}>
                                <th style={{ textAlign: 'left', padding: '0.22rem' }}>MSSV</th>
                                <th style={{ textAlign: 'left', padding: '0.22rem' }}>Họ tên</th>
                                <th style={{ textAlign: 'left', padding: '0.22rem' }}>Mật khẩu</th>
                                <th style={{ textAlign: 'left', padding: '0.22rem' }}>Trạng thái</th>
                              </tr>
                            </thead>
                            <tbody>
                              {importResult.created_accounts.slice(0, 50).map((acc: any, idx: number) => (
                                <tr key={idx} style={{ borderTop: '1px solid #e0f2fe' }}>
                                  <td style={{ padding: '0.22rem', fontWeight: 700, color: '#0c4a6e' }}>{acc.username}</td>
                                  <td style={{ padding: '0.22rem' }}>{acc.full_name}</td>
                                  <td style={{ padding: '0.22rem', fontFamily: 'monospace', color: '#b45309' }}>{acc.plain_password}</td>
                                  <td style={{ padding: '0.22rem' }}>
                                    {acc.status === 'created' ? 'Tạo mới' : 'Cập nhật'}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                          {importResult.created_accounts.length > 50 && (
                            <small style={{ color: '#64748b' }}>...và {importResult.created_accounts.length - 50} tài khoản khác</small>
                          )}
                        </div>
                      )}
                      <div style={{ marginTop: '0.45rem', display: 'flex', justifyContent: 'flex-end' }}>
                        <button
                          type="button"
                          className="utc-btn-primary utc-btn-sm"
                          onClick={() => {
                            setShowImportModal(false);
                            setImportFile(null);
                            setImportResult(null);
                            const b = batches.find((x) => x.id === selectedBatchId);
                            if (b && !showBatchConfigModal) handleOpenStudentsModal(b);
                            else setBatchDetailTab('students');
                          }}
                        >
                          <Users size={13} />
                          <span>Xem danh sách sinh viên đợt</span>
                        </button>
                      </div>
                    </div>
                  )}
                </div>

                <div className="utc-modal-foot">
                  <button
                    type="button"
                    onClick={() => {
                      setShowImportModal(false);
                      setImportFile(null);
                      setImportResult(null);
                    }}
                    className="utc-btn-cancel"
                    disabled={importing}
                  >
                    Đóng
                  </button>
                  <button type="submit" disabled={importing} className="utc-btn-emerald">
                    {importing ? <><span className="m-spinner" aria-hidden="true" /> Đang phân tích &amp; import...</> : 'Bắt Đầu Import'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* MODAL 3: MANUAL ADD STUDENT FORM */}
        {showAddStudentModal && (
          <div
            className="utc-modal-backdrop"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget && !addLoading) setShowAddStudentModal(false);
            }}
          >
            <div className="utc-modal-card" style={{ maxWidth: '600px' }}>
              <div className="utc-modal-head">
                <h4>Thêm Sinh Viên Thủ Công Vào Đợt ĐATN</h4>
                <button
                  type="button"
                  onClick={() => setShowAddStudentModal(false)}
                  className="utc-btn-close"
                  disabled={addLoading}
                  aria-label="Đóng"
                >
                  <X size={18} />
                </button>
              </div>

              <form onSubmit={handleAddStudentSubmit}>
                <div className="utc-modal-body">
                  {addError && (
                    <div className="utc-error-alert">{addError}</div>
                  )}

                  {/* Required Fields: MSSV & Họ và Tên */}
                  <div className="utc-form-grid-2">
                    <div className="utc-form-group">
                      <label>
                        Mã Sinh Viên (MSSV) <span style={{ color: '#dc2626' }}>*</span>
                      </label>
                      <input
                        type="text"
                        required
                        placeholder="VD: 201200021"
                        value={addMssv}
                        onChange={(e) => {
                          const val = e.target.value.trim();
                          setAddMssv(val);
                          if (!addEmail || addEmail.endsWith('@sv.utc.edu.vn')) {
                            setAddEmail(val ? `${val.toLowerCase()}@sv.utc.edu.vn` : '');
                          }
                          if (addTouched.mssv) {
                            setAddErrors((prev) => ({ ...prev, mssv: validateMssv(val) }));
                          }
                        }}
                        onBlur={() => {
                          setAddTouched((prev) => ({ ...prev, mssv: true }));
                          setAddErrors((prev) => ({ ...prev, mssv: validateMssv(addMssv) }));
                        }}
                        className={`utc-input ${addTouched.mssv && addErrors.mssv ? 'input-error' : ''}`}
                        style={addTouched.mssv && addErrors.mssv ? { borderColor: '#dc2626' } : undefined}
                        autoFocus
                      />
                      {addTouched.mssv && addErrors.mssv && (
                        <span style={{ color: '#dc2626', fontSize: '0.78rem' }}>
                          {addErrors.mssv}
                        </span>
                      )}
                    </div>

                    <div className="utc-form-group">
                      <label>
                        Họ và Tên <span style={{ color: '#dc2626' }}>*</span>
                      </label>
                      <input
                        type="text"
                        required
                        placeholder="VD: Nguyễn Hoàng Minh"
                        value={addFullName}
                        onChange={(e) => {
                          const val = e.target.value;
                          setAddFullName(val);
                          if (addTouched.fullName) {
                            setAddErrors((prev) => ({ ...prev, fullName: validateFullName(val) }));
                          }
                        }}
                        onBlur={() => {
                          setAddTouched((prev) => ({ ...prev, fullName: true }));
                          setAddErrors((prev) => ({ ...prev, fullName: validateFullName(addFullName) }));
                        }}
                        className={`utc-input ${addTouched.fullName && addErrors.fullName ? 'input-error' : ''}`}
                        style={addTouched.fullName && addErrors.fullName ? { borderColor: '#dc2626' } : undefined}
                      />
                      {addTouched.fullName && addErrors.fullName && (
                        <span style={{ color: '#dc2626', fontSize: '0.78rem' }}>
                          {addErrors.fullName}
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Program & Major Selection */}
                  <div className="utc-form-grid-2">
                    <div className="utc-form-group">
                      <label>
                        Hệ đào tạo <span style={{ color: '#dc2626' }}>*</span>
                      </label>
                      <select
                        className="utc-input"
                        value={addEduProgram}
                        onChange={(e) => setAddEduProgram(e.target.value as 'BACHELOR' | 'ENGINEER')}
                      >
                        <option value="BACHELOR">Cử nhân (Bachelor)</option>
                        <option value="ENGINEER">Kỹ sư (Engineer)</option>
                      </select>
                    </div>

                    <div className="utc-form-group">
                      <label>Ngành đào tạo</label>
                      <select
                        className="utc-input"
                        value={addMajor}
                        onChange={(e) => setAddMajor(e.target.value as 'CNTT' | 'KHMT')}
                      >
                        <option value="CNTT">Công nghệ thông tin</option>
                        <option value="KHMT">Khoa học máy tính</option>
                      </select>
                    </div>
                  </div>

                  {/* Class Selection */}
                  <div className="utc-form-group">
                    <label>Lớp sinh hoạt / Lớp học phần</label>
                    <div className={currentBatchClasses.length ? 'utc-form-grid-2' : undefined}>
                      {currentBatchClasses.length > 0 && (
                        <select
                          className="utc-input"
                          value={addClassId}
                          onChange={(e) => {
                            const cid = e.target.value ? Number(e.target.value) : '';
                            setAddClassId(cid);
                            const found = currentBatchClasses.find((c) => c.id === cid);
                            if (found) {
                              setAddClassName(found.class_name);
                              setAddEduProgram((found.education_program as any) || addEduProgram);
                            }
                          }}
                        >
                          <option value="">-- Chọn lớp có sẵn trong đợt --</option>
                          {currentBatchClasses.map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.class_code} - {c.class_name} ({c.education_program})
                            </option>
                          ))}
                        </select>
                      )}
                      <input
                        type="text"
                        placeholder="Hoặc nhập tên lớp (vd: CNTT1-K62)"
                        value={addClassName}
                        onChange={(e) => setAddClassName(e.target.value)}
                        className="utc-input"
                      />
                    </div>
                  </div>

                  {/* Email & Phone */}
                  <div className="utc-form-grid-2">
                    <div className="utc-form-group">
                      <label>Email sinh viên</label>
                      <input
                        type="email"
                        placeholder="vd: 201200021@sv.utc.edu.vn"
                        value={addEmail}
                        onChange={(e) => {
                          const val = e.target.value;
                          setAddEmail(val);
                          if (addTouched.email) {
                            setAddErrors((prev) => ({ ...prev, email: validateEmail(val) }));
                          }
                        }}
                        onBlur={() => {
                          setAddTouched((prev) => ({ ...prev, email: true }));
                          setAddErrors((prev) => ({ ...prev, email: validateEmail(addEmail) }));
                        }}
                        className={`utc-input ${addTouched.email && addErrors.email ? 'input-error' : ''}`}
                        style={addTouched.email && addErrors.email ? { borderColor: '#dc2626' } : undefined}
                      />
                      {addTouched.email && addErrors.email && (
                        <span style={{ color: '#dc2626', fontSize: '0.78rem' }}>
                          {addErrors.email}
                        </span>
                      )}
                    </div>

                    <div className="utc-form-group">
                      <label>Số điện thoại</label>
                      <input
                        type="text"
                        placeholder="vd: 0912345678"
                        value={addPhone}
                        onChange={(e) => {
                          const val = e.target.value;
                          setAddPhone(val);
                          if (addTouched.phone) {
                            setAddErrors((prev) => ({ ...prev, phone: validatePhone(val) }));
                          }
                        }}
                        onBlur={() => {
                          setAddTouched((prev) => ({ ...prev, phone: true }));
                          setAddErrors((prev) => ({ ...prev, phone: validatePhone(addPhone) }));
                        }}
                        className={`utc-input ${addTouched.phone && addErrors.phone ? 'input-error' : ''}`}
                        style={addTouched.phone && addErrors.phone ? { borderColor: '#dc2626' } : undefined}
                      />
                      {addTouched.phone && addErrors.phone && (
                        <span style={{ color: '#dc2626', fontSize: '0.78rem' }}>
                          {addErrors.phone}
                        </span>
                      )}
                    </div>
                  </div>

                  <div style={{ background: '#f8fafc', padding: '0.75rem 0.9rem', borderRadius: 8, border: '1px solid #e2e8f0', fontSize: '0.82rem', color: '#475569' }}>
                    <strong>Ghi chú:</strong> Mật khẩu khởi tạo mặc định là <code>Sv@123456</code>. Sinh viên có thể đổi mật khẩu sau khi đăng nhập.
                  </div>
                </div>

                <div className="utc-modal-foot">
                  <button
                    type="button"
                    onClick={() => setShowAddStudentModal(false)}
                    className="utc-btn-cancel"
                    disabled={addLoading}
                  >
                    Hủy
                  </button>
                  <button
                    type="submit"
                    className="utc-btn-primary"
                    disabled={addLoading}
                  >
                    {addLoading ? <><span className="m-spinner" aria-hidden="true" /> Đang lưu...</> : 'Lưu Sinh Viên'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* MODAL 4: CREATE DEPARTMENT */}
        {showDeptModal && (
          <div
            className="utc-modal-backdrop"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget && !savingDept) setShowDeptModal(false);
            }}
          >
            <div className="utc-modal-card">
              <div className="utc-modal-head">
                <h4>Thêm Bộ Môn Chuyên Môn Trực Thuộc Khoa CNTT</h4>
                <button
                  type="button"
                  onClick={() => setShowDeptModal(false)}
                  className="utc-btn-close"
                  disabled={savingDept}
                  aria-label="Đóng"
                >
                  <X size={18} />
                </button>
              </div>
              <form onSubmit={handleCreateDepartment}>
                <div className="utc-modal-body">
                  <div className="utc-form-group">
                    <label>Mã Bộ Môn:</label>
                    <input
                      type="text"
                      required
                      placeholder="VD: CNPM, MHTTT, KHMT, HTTT"
                      value={deptCode}
                      onChange={(e) => setDeptCode(e.target.value)}
                      className="utc-input"
                    />
                  </div>
                  <div className="utc-form-group">
                    <label>Tên Bộ Môn:</label>
                    <input
                      type="text"
                      required
                      placeholder="VD: Bộ môn Công nghệ Phần mềm"
                      value={deptName}
                      onChange={(e) => setDeptName(e.target.value)}
                      className="utc-input"
                    />
                  </div>
                  <div className="utc-form-group">
                    <label>Mô tả chuyên môn:</label>
                    <textarea
                      rows={3}
                      placeholder="Mô tả các hướng nghiên cứu trọng tâm..."
                      value={deptDesc}
                      onChange={(e) => setDeptDesc(e.target.value)}
                      className="utc-input"
                    />
                  </div>
                </div>
                <div className="utc-modal-foot">
                  <button type="button" onClick={() => setShowDeptModal(false)} className="utc-btn-cancel" disabled={savingDept}>
                    Hủy
                  </button>
                  <button type="submit" className="utc-btn-primary" disabled={savingDept}>
                    {savingDept ? <><span className="m-spinner" aria-hidden="true" /> Đang lưu...</> : 'Lưu Bộ Môn'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* MODAL: EDIT DEPARTMENT */}
        {editingDept && (
          <div
            className="utc-modal-backdrop"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget && !savingEditDept) setEditingDept(null);
            }}
          >
            <div className="utc-modal-card">
              <div className="utc-modal-head">
                <h4>Chỉnh Sửa Bộ Môn: {formatDeptName(editingDept.code, editingDept.name)}</h4>
                <button
                  type="button"
                  onClick={() => setEditingDept(null)}
                  className="utc-btn-close"
                  disabled={savingEditDept}
                  aria-label="Đóng"
                >
                  <X size={18} />
                </button>
              </div>
              <form onSubmit={handleSaveEditDept}>
                <div className="utc-modal-body">
                  <div className="utc-form-group">
                    <label>Mã Bộ Môn:</label>
                    <input
                      type="text"
                      required
                      value={editDeptCode}
                      onChange={(e) => setEditDeptCode(e.target.value)}
                      className="utc-input"
                    />
                  </div>
                  <div className="utc-form-group">
                    <label>Tên Bộ Môn:</label>
                    <input
                      type="text"
                      required
                      value={editDeptName}
                      onChange={(e) => setEditDeptName(e.target.value)}
                      className="utc-input"
                    />
                  </div>
                  <div className="utc-form-group">
                    <label>Mô tả chuyên môn:</label>
                    <textarea
                      rows={3}
                      value={editDeptDesc}
                      onChange={(e) => setEditDeptDesc(e.target.value)}
                      className="utc-input"
                    />
                  </div>
                </div>
                <div className="utc-modal-foot">
                  <button type="button" onClick={() => setEditingDept(null)} className="utc-btn-cancel" disabled={savingEditDept}>
                    Hủy
                  </button>
                  <button type="submit" className="utc-btn-primary" disabled={savingEditDept}>
                    {savingEditDept ? <><span className="m-spinner" aria-hidden="true" /> Đang lưu...</> : <><Save size={15} /> Lưu Thay Đổi</>}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* MODAL: VIEW LECTURERS OF DEPARTMENT */}
        {selectedDeptForSupervisors && (() => {
          const liveDept = departments.find((d) => d.id === selectedDeptForSupervisors.id) || selectedDeptForSupervisors;
          const activeDeptSupervisors = getSupervisorsForDept(liveDept);
          const filteredDeptSupervisors = activeDeptSupervisors.filter((s) => {
            if (deptSupervisorTitleFilter === 'GS_PGS') {
              const t = (s.academic_title || '').toUpperCase();
              if (!t.includes('PGS') && !t.includes('GS')) return false;
            } else if (deptSupervisorTitleFilter === 'TS') {
              const t = (s.academic_title || '').toUpperCase();
              if (!t.includes('TS') || t.includes('PGS') || t.includes('GS')) return false;
            } else if (deptSupervisorTitleFilter === 'THS') {
              const t = (s.academic_title || '').toUpperCase();
              if (!t.includes('THS')) return false;
            }

            if (!deptSupervisorSearch.trim()) return true;
            const q = deptSupervisorSearch.toLowerCase().trim();
            return (
              (s.user_full_name || s.username || '').toLowerCase().includes(q) ||
              (s.supervisor_id || '').toLowerCase().includes(q) ||
              (s.academic_title || '').toLowerCase().includes(q) ||
              ((s as any).email || '').toLowerCase().includes(q) ||
              (s.phone_number || '').toLowerCase().includes(q) ||
              (s.research_interest || '').toLowerCase().includes(q)
            );
          });

          return (
            <div
              className="utc-dept-modal-backdrop"
              onMouseDown={(e) => {
                if (e.target === e.currentTarget) setSelectedDeptForSupervisors(null);
              }}
            >
              <div className="utc-dept-modal-container">
                {/* Header */}
                <div className="utc-dept-modal-header">
                  <div className="utc-dept-modal-title-group">
                    <div className="utc-dept-modal-badge-row">
                      <span className="utc-dept-modal-code-badge">
                        {liveDept.code}
                      </span>
                      <span style={{ fontSize: '0.8rem', opacity: 0.9 }}>
                        Khoa Công nghệ Thông tin - UTC
                      </span>
                    </div>
                    <h3 className="utc-dept-modal-title">
                      Danh Sách Giảng Viên — {formatDeptName(liveDept.code, liveDept.name)}
                    </h3>
                    <p className="utc-dept-modal-subtitle">
                      Tổng số {activeDeptSupervisors.length} giảng viên đang công tác và tham gia hướng dẫn đồ án tốt nghiệp
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedDeptForSupervisors(null)}
                    className="utc-dept-modal-close-btn"
                    title="Đóng"
                    aria-label="Đóng"
                  >
                    <X size={18} />
                  </button>
                </div>

                {/* Sub Toolbar: Search + Title Filters + Actions */}
                <div className="utc-dept-modal-toolbar">
                  <div className="utc-dept-search-box" style={{ maxWidth: '340px' }}>
                    <span className="utc-dept-search-icon"><Search size={15} /></span>
                    <input
                      type="text"
                      placeholder="Tìm tên GV, mã GV, email, SĐT, hướng NC..."
                      value={deptSupervisorSearch}
                      onChange={(e) => setDeptSupervisorSearch(e.target.value)}
                    />
                  </div>

                  <div className="utc-dept-modal-filter-pills">
                    <button
                      type="button"
                      className={`utc-dept-filter-pill ${deptSupervisorTitleFilter === 'ALL' ? 'active' : ''}`}
                      onClick={() => setDeptSupervisorTitleFilter('ALL')}
                    >
                      Tất cả ({activeDeptSupervisors.length})
                    </button>
                    <button
                      type="button"
                      className={`utc-dept-filter-pill ${deptSupervisorTitleFilter === 'GS_PGS' ? 'active' : ''}`}
                      onClick={() => setDeptSupervisorTitleFilter('GS_PGS')}
                    >
                      GS / PGS ({activeDeptSupervisors.filter(s => {
                        const t = (s.academic_title || '').toUpperCase();
                        return t.includes('PGS') || t.includes('GS');
                      }).length})
                    </button>
                    <button
                      type="button"
                      className={`utc-dept-filter-pill ${deptSupervisorTitleFilter === 'TS' ? 'active' : ''}`}
                      onClick={() => setDeptSupervisorTitleFilter('TS')}
                    >
                      Tiến sĩ ({activeDeptSupervisors.filter(s => {
                        const t = (s.academic_title || '').toUpperCase();
                        return t.includes('TS') && !t.includes('PGS') && !t.includes('GS');
                      }).length})
                    </button>
                    <button
                      type="button"
                      className={`utc-dept-filter-pill ${deptSupervisorTitleFilter === 'THS' ? 'active' : ''}`}
                      onClick={() => setDeptSupervisorTitleFilter('THS')}
                    >
                      Thạc sĩ ({activeDeptSupervisors.filter(s => (s.academic_title || '').toUpperCase().includes('THS')).length})
                    </button>
                  </div>

                  <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      onClick={() => exportDeptSupervisorsToCSV(liveDept, filteredDeptSupervisors)}
                      className="utc-btn-cancel utc-btn-sm"
                      title="Xuất file CSV danh sách giảng viên"
                    >
                      <Download size={14} />
                      <span>Xuất CSV</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleOpenAssignSupervisor(liveDept)}
                      className="utc-btn-primary utc-btn-sm"
                    >
                      <Plus size={14} />
                      <span>Gán Giảng Viên</span>
                    </button>
                  </div>
                </div>

                {/* Body: List of Supervisors */}
                <div className="utc-dept-modal-body">
                  {filteredDeptSupervisors.length === 0 ? (
                    <div className="utc-dept-empty-box">
                      <div className="utc-dept-empty-title">
                        {activeDeptSupervisors.length === 0
                          ? `Bộ môn "${formatDeptName(liveDept.code, liveDept.name)}" hiện chưa có giảng viên nào.`
                          : 'Không tìm thấy giảng viên nào khớp với bộ lọc tìm kiếm.'}
                      </div>
                      <p className="utc-dept-empty-desc">
                        {activeDeptSupervisors.length === 0
                          ? 'Bạn có thể gán các giảng viên từ danh sách toàn khoa vào bộ môn này để phân chia đề tài và hội đồng.'
                          : 'Vui lòng thử tìm kiếm với từ khóa khác hoặc bấm "Tất cả" trên bộ lọc học vị.'}
                      </p>
                      {activeDeptSupervisors.length === 0 && (
                        <button
                          type="button"
                          onClick={() => handleOpenAssignSupervisor(liveDept)}
                          className="utc-btn-primary"
                          style={{ margin: '0 auto' }}
                        >
                          <Plus size={16} />
                          <span>Gán Giảng Viên Vào Bộ Môn Ngay</span>
                        </button>
                      )}
                    </div>
                  ) : (
                    <div className="utc-table-container">
                      <table className="m-stagger utc-dept-sup-table">
                        <thead>
                          <tr>
                            <th style={{ width: '50px' }}>STT</th>
                            <th>Giảng Viên</th>
                            <th style={{ width: '130px' }}>Học Vị</th>
                            <th>Thông Tin Liên Hệ</th>
                            <th style={{ width: '130px' }}>Hệ Số Capacity</th>
                            <th>Hướng Nghiên Cứu</th>
                            <th style={{ width: '100px', textAlign: 'center' }}>Thao Tác</th>
                          </tr>
                        </thead>
                        <tbody>
                          {filteredDeptSupervisors.map((s, idx) => {
                            const titleUpper = (s.academic_title || '').toUpperCase();
                            let tagClass = 'tag-ths';
                            if (titleUpper.includes('PGS') || titleUpper.includes('GS')) tagClass = 'tag-pgs';
                            else if (titleUpper.includes('TS')) tagClass = 'tag-ts';

                            const colors = ['#0284c7', '#7c3aed', '#059669', '#d97706', '#ec4899'];
                            const initial = (s.user_full_name || s.username || '').split(' ').pop()?.[0] || 'G';

                            return (
                              <tr key={s.id || idx}>
                                <td style={{ color: '#64748b', fontWeight: 600 }}>{idx + 1}</td>
                                <td>
                                  <div className="utc-sup-name-cell">
                                    <div
                                      className="utc-sup-avatar-circle"
                                      style={{ background: colors[idx % colors.length] }}
                                    >
                                      {initial}
                                    </div>
                                    <div className="utc-sup-name-info">
                                      <span className="utc-sup-fullname">{s.user_full_name || s.username}</span>
                                      <span className="utc-sup-code">Mã GV: {s.supervisor_id || 'N/A'}</span>
                                    </div>
                                  </div>
                                </td>
                                <td>
                                  <span className={`utc-academic-tag ${tagClass}`}>
                                    {s.academic_title || 'ThS'}
                                  </span>
                                </td>
                                <td>
                                  <div style={{ display: 'flex', flexDirection: 'column', gap: '3px', fontSize: '0.8rem' }}>
                                    {(s as any).email && (
                                      <span style={{ color: '#0284c7', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                                        <Mail size={12} /> {(s as any).email}
                                      </span>
                                    )}
                                    <span style={{ color: '#64748b', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                                      <Phone size={12} /> {s.phone_number || 'Chưa cập nhật'}
                                    </span>
                                  </div>
                                </td>
                                <td>
                                  <span style={{ fontWeight: 700, color: '#0f172a', background: '#f1f5f9', padding: '3px 8px', borderRadius: '6px' }}>
                                    {s.academic_rank_multiplier ? `${s.academic_rank_multiplier}x` : '1.0x'}
                                  </span>
                                </td>
                                <td>
                                  <div style={{ maxWidth: '240px', fontSize: '0.8rem', color: '#475569' }}>
                                    {s.research_interest ? (
                                      <span title={s.research_interest}>
                                        {s.research_interest.length > 50 ? `${s.research_interest.slice(0, 50)}...` : s.research_interest}
                                      </span>
                                    ) : (
                                      <span style={{ color: '#94a3b8', fontStyle: 'italic' }}>Chưa cập nhật</span>
                                    )}
                                  </div>
                                </td>
                                <td style={{ textAlign: 'center' }}>
                                  <button
                                    type="button"
                                    className="utc-dept-icon-btn"
                                    onClick={() => handleOpenEditSupervisor(s)}
                                    title="Chỉnh sửa học vị, hệ số và chuyên ngành của GV"
                                    aria-label={`Chỉnh sửa ${s.user_full_name || s.username}`}
                                  >
                                    <Pencil size={14} />
                                  </button>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                {/* Modal Footer */}
                <div className="utc-dept-modal-footer">
                  <div style={{ fontSize: '0.82rem', color: '#64748b' }}>
                    Hiển thị <strong>{filteredDeptSupervisors.length}</strong> / {activeDeptSupervisors.length} giảng viên của bộ môn
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedDeptForSupervisors(null)}
                    className="utc-btn-cancel"
                  >
                    Đóng
                  </button>
                </div>
              </div>
            </div>
          );
        })()}

        {/* MODAL: ASSIGN SUPERVISOR TO DEPARTMENT */}
        {showAssignSupervisorModal && targetDeptForAssign && (
          <div
            className="utc-modal-backdrop"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget && !assigningLoading) setShowAssignSupervisorModal(false);
            }}
          >
            <div className="utc-modal-card">
              <div className="utc-modal-head">
                <h4>Gán Giảng Viên Vào {formatDeptName(targetDeptForAssign.code, targetDeptForAssign.name)}</h4>
                <button
                  type="button"
                  onClick={() => setShowAssignSupervisorModal(false)}
                  className="utc-btn-close"
                  disabled={assigningLoading}
                  aria-label="Đóng"
                >
                  <X size={18} />
                </button>
              </div>
              <form onSubmit={handleSaveAssignSupervisor}>
                <div className="utc-modal-body">
                  <div className="utc-form-group">
                    <label>Chọn Giảng Viên:</label>
                    <select
                      required
                      value={selectedAssignSupervisorId}
                      onChange={(e) => setSelectedAssignSupervisorId(e.target.value ? Number(e.target.value) : '')}
                      className="utc-input"
                    >
                      <option value="">-- Chọn giảng viên từ danh sách toàn khoa --</option>
                      {supervisors.map((s) => {
                        const curDeptName = formatDepartmentName(s.department_name || departments.find(d => d.id === s.department_obj)?.name, s.department_code);
                        return (
                          <option key={s.id} value={s.id}>
                            {s.academic_title || 'ThS'} {s.user_full_name || s.username} ({s.supervisor_id}) — [Hiện tại: {curDeptName}]
                          </option>
                        );
                      })}
                    </select>
                  </div>
                  <p style={{ fontSize: '0.82rem', color: '#64748b', margin: 0 }}>
                    * Lưu ý: Giảng viên được chọn sẽ được phân công trực thuộc Bộ môn <strong>{formatDeptName(targetDeptForAssign.code, targetDeptForAssign.name)} ({targetDeptForAssign.code})</strong>.
                  </p>
                </div>
                <div className="utc-modal-foot">
                  <button type="button" onClick={() => setShowAssignSupervisorModal(false)} className="utc-btn-cancel" disabled={assigningLoading}>
                    Hủy
                  </button>
                  <button type="submit" className="utc-btn-primary" disabled={assigningLoading || !selectedAssignSupervisorId}>
                    {assigningLoading ? <><span className="m-spinner" aria-hidden="true" /> Đang lưu...</> : 'Xác Nhận Gán'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* MODAL 5: EDIT SUPERVISOR */}
        {editingSupervisor && (
          <div
            className="utc-modal-backdrop"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget && !savingSupervisor) setEditingSupervisor(null);
            }}
          >
            <div className="utc-modal-card">
              <div className="utc-modal-head">
                <h4>Cập Nhật Hồ Sơ Giảng Viên: {editingSupervisor.user_full_name}</h4>
                <button
                  type="button"
                  onClick={() => setEditingSupervisor(null)}
                  className="utc-btn-close"
                  disabled={savingSupervisor}
                  aria-label="Đóng"
                >
                  <X size={18} />
                </button>
              </div>
              <form onSubmit={handleSaveSupervisor}>
                <div className="utc-modal-body">
                  <div className="utc-form-group">
                    <label>Học vị / Học hàm:</label>
                    <select
                      className="utc-input"
                      value={supTitle}
                      onChange={(e) => {
                        const t = e.target.value;
                        setSupTitle(t);
                        if (t === 'GS.TS') setSupMultiplier(2.0);
                        else if (t === 'PGS.TS') setSupMultiplier(1.5);
                        else if (t === 'TS') setSupMultiplier(1.2);
                        else setSupMultiplier(1.0);
                      }}
                    >
                      <option value="ThS">ThS - Thạc sĩ (Hệ số x1.0)</option>
                      <option value="TS">TS - Tiến sĩ (Hệ số x1.2 - Đủ chuẩn Kỹ sư)</option>
                      <option value="PGS.TS">PGS.TS - Phó Giáo sư (Hệ số x1.5 - Đủ chuẩn Kỹ sư)</option>
                      <option value="GS.TS">GS.TS - Giáo sư (Hệ số x2.0 - Đủ chuẩn Kỹ sư)</option>
                    </select>
                  </div>

                  <div className="utc-form-group">
                    <label>Bộ Môn Chuyên Môn:</label>
                    <select
                      className="utc-input"
                      value={supDeptId}
                      onChange={(e) => setSupDeptId(e.target.value ? Number(e.target.value) : '')}
                    >
                      <option value="">-- Chưa gán bộ môn --</option>
                      {departments.map((d) => (
                        <option key={d.id} value={d.id}>{formatDepartmentName(d.name, d.code)} ({d.code})</option>
                      ))}
                    </select>
                  </div>

                  <div className="utc-form-group">
                    <label>Hệ số Capacity (Tự động nhân với chỉ tiêu cơ sở):</label>
                    <input
                      type="number"
                      step="0.1"
                      min="0.5"
                      max="5.0"
                      value={supMultiplier}
                      onChange={(e) => setSupMultiplier(parseFloat(e.target.value) || 1.0)}
                      className="utc-input"
                    />
                    <small>
                      Chỉ tiêu tối đa của GV = Base Quota × Hệ số ({supMultiplier}).
                    </small>
                  </div>

                  <div className="utc-form-group">
                    <label>Chuyên ngành / Hướng nghiên cứu được phép hướng dẫn:</label>
                    <div
                      style={{
                        display: 'grid',
                        gridTemplateColumns: 'repeat(auto-fill, minmax(min(240px, 100%), 1fr))',
                        gap: '6px',
                        maxHeight: '180px',
                        overflowY: 'auto',
                        padding: '10px',
                        border: '1px solid #cbd5e1',
                        borderRadius: '10px',
                        background: '#f8fafc',
                      }}
                    >
                      {topicAreas.length === 0 ? (
                        <span style={{ color: '#64748b', fontSize: '0.82rem' }}>
                          Chưa có chuyên ngành nào trong hệ thống.
                        </span>
                      ) : (
                        topicAreas.map((t) => (
                          <label
                            key={t.id}
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              gap: '8px',
                              fontSize: '0.82rem',
                              color: '#334155',
                              cursor: 'pointer',
                            }}
                          >
                            <input
                              type="checkbox"
                              checked={supTopicAreaIds.includes(t.id)}
                              onChange={(e) =>
                                setSupTopicAreaIds((prev) =>
                                  e.target.checked
                                    ? [...prev, t.id]
                                    : prev.filter((id) => id !== t.id)
                                )
                              }
                            />
                            <span>{t.name}</span>
                          </label>
                        ))
                      )}
                    </div>
                    <small>
                      Chuyên ngành đã gán sẽ được dùng để lọc &amp; đề xuất giảng viên cho sinh viên khi họ chọn hướng nghiên cứu.
                    </small>
                  </div>

                  <div className="utc-form-group">
                    <label>Hướng nghiên cứu chuyên sâu:</label>
                    <textarea
                      rows={3}
                      value={supInterest}
                      onChange={(e) => setSupInterest(e.target.value)}
                      placeholder="VD: Trí tuệ nhân tạo, Big Data, Phát triển phần mềm doanh nghiệp..."
                      className="utc-input"
                    />
                  </div>
                </div>

                <div className="utc-modal-foot">
                  <button type="button" onClick={() => setEditingSupervisor(null)} className="utc-btn-cancel" disabled={savingSupervisor}>
                    Hủy
                  </button>
                  <button type="submit" className="utc-btn-primary" disabled={savingSupervisor}>
                    {savingSupervisor ? <><span className="m-spinner" aria-hidden="true" /> Đang lưu...</> : <><Save size={15} /> Lưu Thay Đổi</>}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* MODAL 5: VIEW STUDENTS IN BATCH */}
        {showStudentsModal && studentsModalBatch && (() => {
          const distinctClasses = Array.from(
            new Set(
              studentsList
                .map((s) => s.student_profile?.class_name || s.student_profile?.department)
                .filter(Boolean)
            )
          ).sort();

          const filteredStudentsList = studentsList.filter((s) => {
            const studentClass = s.student_profile?.class_name || s.student_profile?.department || '';
            if (studentsFilterClass !== 'ALL' && studentClass !== studentsFilterClass) {
              return false;
            }
            if (studentsSearch.trim()) {
              const q = studentsSearch.toLowerCase();
              const mssv = (s.student_profile?.registration_no || s.username || '').toLowerCase();
              const name = (s.full_name || `${s.last_name || ''} ${s.first_name || ''}`).toLowerCase();
              const clsName = studentClass.toLowerCase();
              const email = (s.email || '').toLowerCase();
              const phone = (s.student_profile?.phone_number || '').toLowerCase();
              return mssv.includes(q) || name.includes(q) || clsName.includes(q) || email.includes(q) || phone.includes(q);
            }
            return true;
          });

          return (
            <div
              className="utc-modal-backdrop"
              onMouseDown={(e) => {
                if (e.target === e.currentTarget) setShowStudentsModal(false);
              }}
            >
              <div className="utc-modal-card" style={{ maxWidth: '1040px', width: '96%', maxHeight: '90dvh' }}>
                <div className="utc-modal-head">
                  <div>
                    <h4>Danh Sách Sinh Viên — {studentsModalBatch.batch_name} ({studentsModalBatch.batch_code})</h4>
                    <p className="utc-classes-subtitle">
                      Tổng số sinh viên: <strong>{studentsList.length}</strong> (Hiển thị: <strong>{filteredStudentsList.length}</strong>)
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowStudentsModal(false)}
                    className="utc-btn-close"
                    aria-label="Đóng"
                  >
                    <X size={18} />
                  </button>
                </div>

                <div className="utc-modal-body" style={{ gap: '0.9rem' }}>
                  {/* Filter controls */}
                  <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'center' }}>
                    <div className="utc-search-field" style={{ flex: '1 1 260px', maxWidth: 'none' }}>
                      <span className="utc-search-field-icon">
                        <Search size={15} />
                      </span>
                      <input
                        type="text"
                        placeholder="Tìm kiếm theo MSSV, Họ tên, SĐT, Email..."
                        value={studentsSearch}
                        onChange={(e) => setStudentsSearch(e.target.value)}
                        className="utc-search-input"
                      />
                    </div>
                    <div style={{ flex: '1 1 200px', minWidth: 0 }}>
                      <select
                        value={studentsFilterClass}
                        onChange={(e) => setStudentsFilterClass(e.target.value)}
                        className="utc-input"
                      >
                        <option value="ALL">-- Tất cả lớp sinh hoạt ({studentsList.length}) --</option>
                        {distinctClasses.map((cls) => (
                          <option key={cls} value={cls}>
                            {cls} ({studentsList.filter((s) => (s.student_profile?.class_name || s.student_profile?.department) === cls).length})
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  {/* Students Table */}
                  {studentsModalLoading ? (
                    <div className="utc-loading-box">Đang tải danh sách sinh viên...</div>
                  ) : filteredStudentsList.length === 0 ? (
                    <div className="utc-empty-box">
                      {studentsList.length === 0 ? 'Đợt này chưa có sinh viên nào. Hãy thực hiện Import Excel.' : 'Không tìm thấy sinh viên phù hợp với bộ lọc.'}
                    </div>
                  ) : (
                    <div className="utc-classes-table-wrapper">
                      <table className="m-stagger utc-classes-table">
                        <thead>
                          <tr>
                            <th style={{ width: '50px', textAlign: 'center' }}>STT</th>
                            <th>MSSV</th>
                            <th>Họ và Tên</th>
                            <th>Lớp sinh hoạt</th>
                            <th>Ngành</th>
                            <th>Hệ ĐT</th>
                            <th>Số điện thoại</th>
                            <th>Email</th>
                          </tr>
                        </thead>
                        <tbody>
                          {filteredStudentsList.map((std, idx) => {
                            const prof = std.student_profile || {};
                            const fullName = std.full_name || `${std.last_name || ''} ${std.first_name || ''}`.trim() || std.username;
                            const mssv = prof.registration_no || std.username;
                            const className = prof.class_name || prof.department || '—';
                            const major = prof.major || (className.includes('KHMT') ? 'KHMT' : 'CNTT');
                            const eduProgram = prof.program_type || (studentsModalBatch.program_type === 'ENGINEER' ? 'Kỹ sư' : 'Cử nhân');
                            return (
                              <tr key={std.id || idx}>
                                <td className="text-center text-muted">{idx + 1}</td>
                                <td className="font-bold font-mono text-blue">{mssv}</td>
                                <td className="font-semibold">{fullName}</td>
                                <td>
                                  <span className="utc-badge-prog">{className}</span>
                                </td>
                                <td>
                                  <span className="utc-badge-prog">{major}</span>
                                </td>
                                <td>
                                  <span className={`utc-badge-edu ${studentsModalBatch.program_type === 'ENGINEER' ? 'edu-ks' : 'edu-cn'}`}>
                                    {eduProgram}
                                  </span>
                                </td>
                                <td>{prof.phone_number || '—'}</td>
                                <td className="text-muted">{std.email || '—'}</td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                <div className="utc-modal-foot" style={{ justifyContent: 'space-between' }}>
                  <span style={{ fontSize: '0.85rem', color: '#64748b' }}>
                    Hiển thị {filteredStudentsList.length} / {studentsList.length} sinh viên
                  </span>
                  <button type="button" onClick={() => setShowStudentsModal(false)} className="utc-btn-cancel">
                    Đóng
                  </button>
                </div>
              </div>
            </div>
          );
        })()}
      </div>
    </AdminLayout>
  );
};
