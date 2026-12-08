import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
import io
import re
import random
import string
import unicodedata
from django.db import transaction
from django.db.models import Q
from django.contrib.auth.hashers import get_hasher, make_password
from app.models import (
    CustomUser,
    Student,
    Supervisor,
    SupervisorQuota,
    AcademicBatch,
    CourseClass,
    GraduationProject,
    AuditLog
)

BULK_IMPORT_PBKDF2_ITERATIONS = 100_000


def _hash_import_password(plain_password: str) -> str:
    """Hash initial student password with PBKDF2-SHA256 (100k iterations) during bulk import.

    Prevents 600k-iteration PBKDF2 across hundreds of rows from hitting Render's 100-second
    reverse-proxy timeout on 0.1 vCPU instances while keeping strong salted PBKDF2-SHA256
    hashing (and respecting test PASSWORD_HASHERS overrides).
    """
    hasher = get_hasher()
    if (
        getattr(hasher, "algorithm", "") == "pbkdf2_sha256"
        and getattr(hasher, "iterations", 0) > BULK_IMPORT_PBKDF2_ITERATIONS
    ):
        return hasher.encode(plain_password, hasher.salt(), iterations=BULK_IMPORT_PBKDF2_ITERATIONS)
    return make_password(plain_password)

def generate_random_password(length=8):
    chars = string.ascii_letters + string.digits + "!@#"
    return "".join(random.choice(chars) for _ in range(length))


def _detect_education_program(value):
    """Return ENGINEER/BACHELOR from common Vietnamese and English tags."""
    raw = str(value or "").strip().lower().replace("đ", "d")
    normalized = "".join(
        char for char in unicodedata.normalize("NFD", raw)
        if unicodedata.category(char) != "Mn"
    )
    normalized = re.sub(r"\s+", " ", normalized)
    if (
        "ky su" in normalized
        or "ki su" in normalized
        or "engineer" in normalized
        or re.search(r"(^|\W)ks($|\W)", normalized)
    ):
        return "ENGINEER"
    if (
        "cu nhan" in normalized
        or "bachelor" in normalized
        or re.search(r"(^|\W)cn($|\W)", normalized)
    ):
        return "BACHELOR"
    return None


def _infer_mssv_column(ws):
    """Tự suy luận cột chứa Mã sinh viên khi file không có dòng tiêu đề chuẩn.

    Chiến lược: quét các dòng dữ liệu, thử từng cột và chấm điểm theo số lượng
    giá trị khớp mẫu MSSV UTC (9 chữ số). Cột có tỉ lệ khớp cao nhất và đủ số
    lượng mẫu sẽ được chọn.

    Trả về chỉ số cột (1-based) hoặc None nếu không xác định được.
    """
    if not ws or ws.max_row < 1 or ws.max_column < 1:
        return None

    sample_rows = list(range(1, min(ws.max_row, 60) + 1))
    if not sample_rows:
        return None

    best_col, best_ratio, best_count = None, 0.0, 0

    for col in range(1, ws.max_column + 1):
        matches = 0
        considered = 0
        for r in sample_rows:
            val = ws.cell(r, col).value
            if val is None or str(val).strip() == "":
                continue
            considered += 1
            s = str(val).strip()
            if s.endswith(".0"):
                s = s[:-2]
            if re.match(r"^\d{9}$", s):
                matches += 1

        if considered == 0 or matches == 0:
            continue

        ratio = matches / considered
        # Yêu cầu tỉ lệ khớp cao (>=60%). Nếu sheet chỉ có 1 dòng dữ liệu thì
        # vẫn chấp nhận (ratio = 1.0) vì các cột khác không thể chứa toàn
        # giá trị 9 chữ số.
        if ratio < 0.6:
            continue
        if matches > best_count or (matches == best_count and ratio > best_ratio):
            best_col, best_ratio, best_count = col, ratio, matches

    return best_col


def _infer_name_column(ws, exclude_col=None):
    """Tự suy luận cột chứa Họ tên khi không có dòng tiêu đề.

    Chọn cột (khác cột MSSV) có nhiều giá trị chữ khác nhau nhất.
    """
    if not ws or ws.max_row < 1 or ws.max_column < 1:
        return None

    sample_rows = list(range(1, min(ws.max_row, 60) + 1))
    best_col, best_score = None, 0

    for col in range(1, ws.max_column + 1):
        if exclude_col and col == exclude_col:
            continue
        values = []
        for r in sample_rows:
            val = ws.cell(r, col).value
            if val is None:
                continue
            s = str(val).strip()
            if not s or re.match(r"^\d+$", s):
                continue
            values.append(s)
        if len(values) < 2:
            continue
        # Ưu tiên cột có tên nhiều từ (họ + tên) và nhiều giá trị khác nhau.
        unique = len(set(values))
        multiword = sum(1 for v in values if len(v.split()) >= 2)
        score = multiword * 2 + unique
        if score > best_score:
            best_score, best_col = score, col

    return best_col

def _parse_sheet_metadata_and_columns(ws, sheet_name, batch_program_type, default_major="CNTT"):
    """Parse sheet-level class metadata and detect table header columns."""
    class_code = sheet_name.strip()
    class_name = f"Lớp {class_code}"
    class_group = ""
    program_type = "KHMT" if default_major == "KHMT" else "DAI_TRA"
    education_program = "ENGINEER" if batch_program_type == "ENGINEER" else "BACHELOR"

    for r in range(1, min(10, ws.max_row + 1)):
        val = str(ws.cell(r, 1).value or "")
        if "Học phần:" in val:
            class_name = val.replace("Học phần:", "").strip()
            match_grp = re.search(r'\((N\d+)\)', class_name)
            if match_grp:
                class_group = match_grp.group(1)
            if "Việt - Anh" in class_name or "Việt Anh" in class_name:
                program_type = "VIET_ANH"
            elif "Khoa học máy tính" in class_name or "KHMT" in class_name:
                program_type = "KHMT"

            detected_course_edu = _detect_education_program(class_name)
            if detected_course_edu:
                education_program = detected_course_edu
            break

    # Fallback: detect education program from sheet name if not found in "Học phần:"
    if not _detect_education_program(class_name):
        detected_sheet_edu = _detect_education_program(class_code)
        if detected_sheet_edu:
            education_program = detected_sheet_edu

    clean_code = re.sub(r'[\s_\-]+', ' ', class_code.lower()).strip()
    compact_code = re.sub(r'[^a-z0-9]', '', class_code.lower())
    generic_keywords = [
        "danh sách", "danh sach", "sinh viên", "sinh vien",
        "sheet", "dssv", "student", "hoc vien", "ds sv", "trang"
    ]
    is_generic_sheet = (
        class_code.lower() in [
            "ds_sinh_vien", "dssv", "danh_sach", "danhsach", "sheet1", "sheet_1", "danh sách",
            "danh_sach_sinh_vien", "danhsachsinhvien", "ds_sv", "dssv_k62", "dssv_k61", "dssv_k63"
        ]
        or any(k in class_code.lower() for k in generic_keywords)
        or any(k in clean_code for k in generic_keywords)
        or any(k in compact_code for k in ["danhsach", "sinhvien", "dssv", "student", "sheet", "trang"])
        or compact_code in ["danhsachsinhvien", "dssinhvien", "dssv", "sheet1", "sheet2", "sheet3", "trang1", "ds"]
    )

    header_row_idx = None
    col_mssv = None
    col_first_name = None
    col_last_name = None
    col_full_name = None
    col_class = None
    col_major = None
    col_education_program = None
    col_phone = None
    col_email = None
    inferred_mssv = False

    def _clean_header_cell(val):
        if not val:
            return ""
        s = str(val).strip().lower()
        s = s.replace("*", "").replace(":", "").replace("(", " ").replace(")", " ")
        s = re.sub(r"\s+", " ", s)
        return s.strip()

    MSSV_STRONG_KEYS = [
        "mã sinh viên", "ma sinh vien", "mã số sinh viên", "ma so sinh vien",
        "mssv", "mã sv", "ma sv", "masv", "mã số sv", "ma so sv",
        "student id", "student_id", "studentid", "mã trình", "số hiệu sinh viên",
    ]
    MSSV_WEAK_KEYS = ["sinh viên", "sinh vien", "mã", "ma"]
    MSSV_KEYS = MSSV_STRONG_KEYS + MSSV_WEAK_KEYS
    FULLNAME_KEYS = [
        "họ và tên", "ho va ten", "họ tên", "ho ten", "họ và tên sinh viên",
        "tên sinh viên", "ten sinh vien", "full name", "fullname", "hoten",
        "họ và tên đầy đủ",
    ]
    LASTNAME_KEYS = [
        "họ đệm", "ho dem", "họ và tên", "họ lót", "ho lot", "họ",
        "last name", "lastname", "họ và tên cuối",
    ]
    FIRSTNAME_KEYS = [
        "tên", "ten", "tên sv", "ten sinh vien", "first name", "firstname",
        "tên thật",
    ]
    CLASS_KEYS = [
        "lớp sinh hoạt", "lop sinh hoat", "lớp quản lý", "lop quan ly",
        "lớp sinh viên", "lop sinh vien", "lớp", "lop", "class", "course class",
        "course_class", "lớp học", "lop hoc", "nhóm", "nhom",
    ]
    MAJOR_KEYS = ["ngành", "nganh", "chuyên ngành", "chuyen nganh", "major", "khoa"]
    EDUCATION_PROGRAM_KEYS = [
        "hệ đào tạo", "he dao tao", "chương trình đào tạo", "chuong trinh dao tao",
        "bậc đào tạo", "bac dao tao", "hệ", "he", "education program", "degree program",
    ]
    PHONE_KEYS = [
        "số điện thoại", "so dien thoai", "điện thoại", "dien thoai",
        "sđt", "sdt", "phone", "mobile", "số di động", "so di dong",
        "điện thoại liên hệ",
    ]
    EMAIL_KEYS = ["email", "e-mail", "hòm thư", "hom thu", "mail", "thư điện tử"]

    def _match_col(row_vals, keywords, exclude_keywords=(), exclude_cols=()):
        best_idx, best_score = None, 0
        for c_idx, val in enumerate(row_vals, start=1):
            if not val or c_idx in exclude_cols:
                continue
            if any(ex in val for ex in exclude_keywords):
                continue
            for kw in keywords:
                if kw == val:
                    score = 100
                elif kw in val:
                    score = 60 + len(kw)
                else:
                    continue
                if score > best_score:
                    best_score, best_idx = score, c_idx
        return best_idx, best_score

    for r in range(1, min(60, ws.max_row + 1)):
        row_vals = [_clean_header_cell(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)]
        if not any(row_vals):
            continue

        cand_mssv, score_mssv = _match_col(row_vals, MSSV_STRONG_KEYS)
        if cand_mssv is None:
            cand_mssv, score_mssv = _match_col(
                row_vals, MSSV_WEAK_KEYS,
                exclude_keywords=("họ", "ho", "tên sinh viên", "ten sinh vien"),
            )
        if cand_mssv is None:
            continue

        other_cols = sum(1 for v in row_vals if v and not any(k in v for k in MSSV_KEYS))
        has_support = any(
            _match_col(row_vals, kws)[0] is not None
            for kws in (FULLNAME_KEYS, LASTNAME_KEYS, FIRSTNAME_KEYS, CLASS_KEYS, MAJOR_KEYS, EDUCATION_PROGRAM_KEYS)
        )
        if score_mssv < 70 and not (has_support and other_cols >= 2):
            continue

        header_row_idx = r
        col_mssv = cand_mssv

        cand_full, _ = _match_col(
            row_vals, FULLNAME_KEYS,
            exclude_keywords=("họ đệm", "ho dem"),
            exclude_cols=(col_mssv,),
        )
        if cand_full:
            col_full_name = cand_full
        else:
            cand_last, _ = _match_col(row_vals, LASTNAME_KEYS, exclude_cols=(col_mssv,))
            cand_first, _ = _match_col(
                row_vals, FIRSTNAME_KEYS,
                exclude_keywords=("họ", "ho"),
                exclude_cols=(col_mssv,),
            )
            if cand_last:
                col_last_name = cand_last
            if cand_first:
                col_first_name = cand_first
        col_class, _ = _match_col(row_vals, CLASS_KEYS, exclude_cols=(col_mssv,))
        col_major, _ = _match_col(row_vals, MAJOR_KEYS, exclude_cols=(col_mssv,))
        col_education_program, _ = _match_col(
            row_vals,
            EDUCATION_PROGRAM_KEYS,
            exclude_cols=tuple(c for c in (col_mssv, col_class, col_major) if c is not None),
        )
        col_phone, _ = _match_col(row_vals, PHONE_KEYS, exclude_cols=(col_mssv,))
        col_email, _ = _match_col(row_vals, EMAIL_KEYS, exclude_cols=(col_mssv,))
        break

    if col_mssv is None:
        col_mssv = _infer_mssv_column(ws)
        if col_mssv is not None:
            header_row_idx = 0
            col_full_name = _infer_name_column(ws, exclude_col=col_mssv)
            inferred_mssv = True

    return {
        "class_code": class_code,
        "class_name": class_name,
        "class_group": class_group,
        "program_type": program_type,
        "education_program": education_program,
        "is_generic_sheet": is_generic_sheet,
        "header_row_idx": header_row_idx,
        "col_mssv": col_mssv,
        "col_first_name": col_first_name,
        "col_last_name": col_last_name,
        "col_full_name": col_full_name,
        "col_class": col_class,
        "col_major": col_major,
        "col_education_program": col_education_program,
        "col_phone": col_phone,
        "col_email": col_email,
        "inferred_mssv": inferred_mssv,
    }


class ExcelImportService:
    @staticmethod
    def import_students_from_excel(
        file_obj,
        batch_id,
        password_strategy="MSSV",
        custom_fixed_password="",
        default_major="CNTT"
    ):
        """
        Import sinh viên và phân loại lớp học phần, chương trình đào tạo (Cử nhân / Kỹ sư).
        """
        try:
            batch = AcademicBatch.objects.get(id=batch_id)
        except AcademicBatch.DoesNotExist:
            return {
                "success": False,
                "error": f"Không tìm thấy đợt ID {batch_id}.",
                "total": 0,
                "created": 0,
                "updated": 0,
                "skipped": 0,
                "errors": [],
                "created_accounts": []
            }

        try:
            wb = openpyxl.load_workbook(file_obj, data_only=True)
        except Exception as ex:
            return {
                "success": False,
                "error": f"Không thể đọc file Excel: {str(ex)}",
                "total": 0,
                "created": 0,
                "updated": 0,
                "skipped": 0,
                "errors": [str(ex)],
                "created_accounts": []
            }

        # A student profile represents one real student and may belong to only
        # one graduation-project batch at a time.  Previously the row import
        # below silently reassigned ``academic_batch`` when the same workbook
        # was uploaded to another batch.  Preflight the complete workbook so a
        # conflicting file is rejected before any class, user, or student is
        # created/updated (no partial import).
        workbook_mssvs = set()
        for worksheet in wb.worksheets:
            for row in worksheet.iter_rows():
                for cell in row:
                    value = cell.value
                    if value is None:
                        continue
                    candidate = str(value).strip()
                    if candidate.endswith(".0"):
                        candidate = candidate[:-2]
                    if re.fullmatch(r"\d{9}", candidate):
                        workbook_mssvs.add(candidate)

        batch_conflicts = list(
            Student.objects.filter(registration_no__in=workbook_mssvs)
            .exclude(academic_batch__isnull=True)
            .exclude(academic_batch=batch)
            .select_related("academic_batch")
            .order_by("registration_no")
        )
        if batch_conflicts:
            conflict_rows = [
                {
                    "registration_no": student.registration_no,
                    "batch_id": student.academic_batch_id,
                    "batch_code": student.academic_batch.batch_code,
                    "batch_name": student.academic_batch.batch_name,
                }
                for student in batch_conflicts
            ]
            conflict_summary = ", ".join(
                f"{item['registration_no']} ({item['batch_name']})"
                for item in conflict_rows[:10]
            )
            if len(conflict_rows) > 10:
                conflict_summary += f", ... và {len(conflict_rows) - 10} sinh viên khác"
            detail = (
                f"Không thể import: có {len(conflict_rows)} sinh viên đã thuộc đợt khác. "
                f"{conflict_summary}. Vui lòng loại các sinh viên này khỏi file hoặc xử lý đợt hiện tại trước."
            )
            return {
                "success": False,
                "error": detail,
                "detail": detail,
                "conflict_type": "STUDENT_ALREADY_IN_ANOTHER_BATCH",
                "conflict_count": len(conflict_rows),
                "conflicts": conflict_rows,
                "total": 0,
                "created": 0,
                "updated": 0,
                "skipped": len(conflict_rows),
                "errors": [detail],
                "created_accounts": [],
            }

        # Preflight: enforce strict education program match for single-program batches
        # (BACHELOR-only or ENGINEER-only). BOTH intentionally accepts both programs.
        if batch.program_type in ("BACHELOR", "ENGINEER"):
            program_mismatches = []
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                if ws.max_row < 2:
                    continue
                meta = _parse_sheet_metadata_and_columns(ws, sheet_name, batch.program_type, default_major)
                col_mssv_pre = meta["col_mssv"]
                if col_mssv_pre is None:
                    continue
                data_start = (meta["header_row_idx"] or 0) + 1
                col_edu_pre = meta["col_education_program"]
                col_cls_pre = meta["col_class"]
                sheet_edu = meta["education_program"]
                sheet_label = meta["class_name"]

                for r in range(data_start, ws.max_row + 1):
                    mssv_val = ws.cell(r, col_mssv_pre).value
                    if not mssv_val:
                        continue
                    mssv = str(mssv_val).strip()
                    if mssv.endswith(".0"):
                        mssv = mssv[:-2]
                    if not re.match(r"^\d{9}$", mssv):
                        continue

                    explicit_edu = (
                        str(ws.cell(r, col_edu_pre).value).strip()
                        if (col_edu_pre and ws.cell(r, col_edu_pre).value)
                        else ""
                    )
                    row_cls = (
                        str(ws.cell(r, col_cls_pre).value).strip()
                        if (col_cls_pre and ws.cell(r, col_cls_pre).value)
                        else ""
                    )
                    detected_edu = _detect_education_program(explicit_edu)
                    if not detected_edu:
                        detected_edu = _detect_education_program(f"{row_cls} {sheet_label} {sheet_name}")
                    student_edu = detected_edu or sheet_edu

                    if student_edu != batch.program_type:
                        program_mismatches.append({
                            "mssv": mssv,
                            "row": r,
                            "sheet": sheet_name,
                            "student_edu": student_edu,
                            "context": row_cls or sheet_name,
                        })

            if program_mismatches:
                expected_label = "Cử nhân" if batch.program_type == "BACHELOR" else "Kỹ sư"
                wrong_label = "Kỹ sư" if batch.program_type == "BACHELOR" else "Cử nhân"
                sample_summary = ", ".join(
                    f"{item['mssv']} ({item['context']})"
                    for item in program_mismatches[:5]
                )
                if len(program_mismatches) > 5:
                    sample_summary += f", ... và {len(program_mismatches) - 5} sinh viên khác"
                detail = (
                    f"Không thể import! Đợt '{batch.batch_name}' chỉ dành cho hệ {expected_label}, "
                    f"nhưng trong file Excel có {len(program_mismatches)} sinh viên thuộc hệ {wrong_label} "
                    f"({sample_summary}). Vui lòng chỉ import danh sách sinh viên hệ {expected_label} "
                    f"hoặc chuyển cấu hình đợt sang 'Cả hai (Hỗn hợp)'."
                )
                return {
                    "success": False,
                    "error": detail,
                    "detail": detail,
                    "conflict_type": "EDUCATION_PROGRAM_MISMATCH",
                    "conflict_count": len(program_mismatches),
                    "expected_program": batch.program_type,
                    "total": 0,
                    "created": 0,
                    "updated": 0,
                    "skipped": len(program_mismatches),
                    "errors": [detail],
                    "created_accounts": [],
                }

        total_count = 0
        created_count = 0
        updated_count = 0
        skipped_count = 0
        errors = []
        created_accounts = []

        # Pre-fetch existing users, students, and classes ONCE across the whole workbook
        # so importing 100-500 students over remote PostgreSQL (Neon) uses ~6 bulk queries
        # instead of 1,500+ per-row queries and savepoints.
        existing_users = (
            {u.username: u for u in CustomUser.objects.filter(username__in=workbook_mssvs)}
            if workbook_mssvs
            else {}
        )
        existing_students = (
            {s.registration_no: s for s in Student.objects.filter(registration_no__in=workbook_mssvs).select_related("user")}
            if workbook_mssvs
            else {}
        )
        existing_students_by_uid = {
            s.user_id: s for s in existing_students.values() if s.user_id
        }
        cached_classes = {c.class_code: c for c in CourseClass.objects.filter(batch=batch)}

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            if ws.max_row < 2:
                continue

            meta = _parse_sheet_metadata_and_columns(ws, sheet_name, batch.program_type, default_major)
            class_code = meta["class_code"]
            class_name = meta["class_name"]
            class_group = meta["class_group"]
            program_type = meta["program_type"]
            education_program = meta["education_program"]
            is_generic_sheet = meta["is_generic_sheet"]
            header_row_idx = meta["header_row_idx"]
            col_mssv = meta["col_mssv"]
            col_first_name = meta["col_first_name"]
            col_last_name = meta["col_last_name"]
            col_full_name = meta["col_full_name"]
            col_class = meta["col_class"]
            col_major = meta["col_major"]
            col_education_program = meta["col_education_program"]
            col_phone = meta["col_phone"]
            col_email = meta["col_email"]

            if meta["inferred_mssv"]:
                errors.append(
                    f"Sheet '{sheet_name}': Không tìm thấy dòng tiêu đề chuẩn. "
                    f"Hệ thống tự động nhận diện cột Mã sinh viên ở cột {col_mssv}."
                )

            if header_row_idx is None or col_mssv is None:
                errors.append(
                    f"Sheet '{sheet_name}': Không tìm thấy cột 'Mã sinh viên (MSSV)' "
                    f"và không thể tự động nhận diện. Sheet này bị bỏ qua."
                )
                continue

            course_class = None
            if not is_generic_sheet:
                course_class = cached_classes.get(class_code)
                if not course_class:
                    course_class = CourseClass.objects.create(
                        batch=batch,
                        class_code=class_code,
                        class_name=class_name,
                        class_group=class_group,
                        program_type=program_type,
                        education_program=education_program
                    )
                else:
                    course_class.class_name = class_name
                    course_class.class_group = class_group
                    course_class.program_type = program_type
                    course_class.education_program = education_program
                    course_class.save()
                cached_classes[class_code] = course_class

            valid_rows = []
            data_start_row = (header_row_idx or 0) + 1
            for r in range(data_start_row, ws.max_row + 1):
                mssv_cell = ws.cell(r, col_mssv).value
                if not mssv_cell:
                    continue
                mssv = str(mssv_cell).strip()
                if mssv.endswith('.0'):
                    mssv = mssv[:-2]

                if not re.match(r"^\d{9}$", mssv):
                    if not re.match(r"^\d+$", mssv):
                        continue
                    low = mssv.lower()
                    if low in ("stt", "mssv", "mã sv", "mã sinh viên", "tổng", "total"):
                        continue
                    skipped_count += 1
                    errors.append(f"Dòng {r}: Mã sinh viên '{mssv}' không hợp lệ (Mã sinh viên UTC phải gồm đúng 9 chữ số).")
                    continue

                valid_rows.append((r, mssv))

            if not valid_rows:
                errors.append(
                    f"Sheet '{sheet_name}': Không có dòng dữ liệu sinh viên hợp lệ "
                    f"(MSSV phải gồm đúng 9 chữ số)."
                )
                continue

            course_cls_name = course_class.class_name if course_class else ""
            parsed_entries = []
            pending_class_specs = {}

            for r, mssv in valid_rows:
                total_count += 1
                first_name = ""
                last_name = ""
                if col_full_name and ws.cell(r, col_full_name).value:
                    full_name = str(ws.cell(r, col_full_name).value).strip()
                    parts = full_name.split()
                    if len(parts) > 1:
                        last_name = " ".join(parts[:-1])
                        first_name = parts[-1]
                    else:
                        first_name = full_name
                else:
                    if col_last_name and ws.cell(r, col_last_name).value:
                        last_name = str(ws.cell(r, col_last_name).value).strip()
                    if col_first_name and ws.cell(r, col_first_name).value:
                        first_name = str(ws.cell(r, col_first_name).value).strip()

                if not first_name and not last_name:
                    skipped_count += 1
                    errors.append(f"Dòng {r}: Thiếu họ và tên sinh viên (MSSV: {mssv}).")
                    continue

                student_class_name = ""
                if col_class and ws.cell(r, col_class).value:
                    student_class_name = str(ws.cell(r, col_class).value).strip()

                phone_number = ""
                if col_phone and ws.cell(r, col_phone).value:
                    phone_number = str(ws.cell(r, col_phone).value).strip()

                email = ""
                if col_email and ws.cell(r, col_email).value:
                    email = str(ws.cell(r, col_email).value).strip()
                if not email:
                    email = f"{mssv}@sv.utc.edu.vn"

                detected_major = default_major
                if col_major and ws.cell(r, col_major).value:
                    maj_val = str(ws.cell(r, col_major).value).strip().lower()
                    if "khoa học máy tính" in maj_val or "khmt" in maj_val:
                        detected_major = "KHMT"
                    else:
                        detected_major = "CNTT"

                student_edu = education_program
                explicit_education = ""
                if col_education_program and ws.cell(r, col_education_program).value:
                    explicit_education = str(ws.cell(r, col_education_program).value).strip().lower()
                detected_education = _detect_education_program(explicit_education)
                if not detected_education:
                    detected_education = _detect_education_program(
                        f"{student_class_name} {course_cls_name}"
                    )
                if detected_education:
                    student_edu = detected_education

                if batch.program_type in ("BACHELOR", "ENGINEER") and student_edu != batch.program_type:
                    skipped_count += 1
                    expected_label = "Cử nhân" if batch.program_type == "BACHELOR" else "Kỹ sư"
                    actual_label = "Kỹ sư" if student_edu == "ENGINEER" else "Cử nhân"
                    errors.append(
                        f"Dòng {r}, MSSV {mssv}: Bỏ qua sinh viên hệ {actual_label} "
                        f"vì đợt '{batch.batch_name}' chỉ dành cho hệ {expected_label}."
                    )
                    continue

                if student_class_name:
                    cls_prog = "DAI_TRA"
                    sc_lower = student_class_name.lower()
                    if "việt anh" in sc_lower or "việt - anh" in sc_lower:
                        cls_prog = "VIET_ANH"
                    elif "khmt" in sc_lower or "khoa học máy tính" in sc_lower or detected_major == "KHMT":
                        cls_prog = "KHMT"
                    target_cls_code = student_class_name
                    if target_cls_code not in cached_classes and target_cls_code not in pending_class_specs:
                        pending_class_specs[target_cls_code] = CourseClass(
                            batch=batch,
                            class_code=target_cls_code,
                            class_name=student_class_name,
                            class_group="",
                            program_type=cls_prog,
                            education_program=student_edu,
                        )
                elif course_class:
                    target_cls_code = course_class.class_code
                else:
                    target_cls_code = f"CNTT_{batch.batch_code}"
                    if target_cls_code not in cached_classes and target_cls_code not in pending_class_specs:
                        pending_class_specs[target_cls_code] = CourseClass(
                            batch=batch,
                            class_code=target_cls_code,
                            class_name=f"Lớp {target_cls_code}",
                            class_group="",
                            program_type="DAI_TRA",
                            education_program=student_edu,
                        )

                if password_strategy == "FIXED" and custom_fixed_password:
                    plain_password = custom_fixed_password.strip()
                elif password_strategy == "RANDOM":
                    plain_password = generate_random_password(8)
                else:
                    plain_password = mssv

                parsed_entries.append({
                    "row": r,
                    "mssv": mssv,
                    "first_name": first_name,
                    "last_name": last_name,
                    "student_class_name": student_class_name,
                    "target_cls_code": target_cls_code,
                    "phone_number": phone_number,
                    "email": email,
                    "detected_major": detected_major,
                    "student_edu": student_edu,
                    "plain_password": plain_password,
                })

            if not parsed_entries:
                continue

            # Pre-hash passwords outside the DB transaction so we never hold DB locks during CPU work
            hashed_passwords = {}
            seen_new_usernames = set()
            for entry in parsed_entries:
                uname = entry["mssv"]
                if uname not in existing_users and uname not in seen_new_usernames:
                    seen_new_usernames.add(uname)
                    hashed_passwords[uname] = _hash_import_password(entry["plain_password"])

            try:
                with transaction.atomic():
                    if pending_class_specs:
                        CourseClass.objects.bulk_create(list(pending_class_specs.values()), ignore_conflicts=True)
                        for c in CourseClass.objects.filter(batch=batch, class_code__in=list(pending_class_specs.keys())):
                            cached_classes[c.class_code] = c

                    new_users_to_create = []
                    users_to_update_map = {}
                    created_usernames_in_sheet = set()

                    for entry in parsed_entries:
                        uname = entry["mssv"]
                        user = existing_users.get(uname)
                        if user is None and uname not in created_usernames_in_sheet:
                            new_user = CustomUser(
                                username=uname,
                                email=entry["email"],
                                first_name=entry["first_name"],
                                last_name=entry["last_name"],
                                user_type="student",
                                is_staff=False,
                                is_active=True,
                                password=hashed_passwords[uname],
                            )
                            new_users_to_create.append(new_user)
                            created_usernames_in_sheet.add(uname)
                        elif user is not None:
                            changed = False
                            if not user.first_name and entry["first_name"]:
                                user.first_name = entry["first_name"]
                                changed = True
                            if not user.last_name and entry["last_name"]:
                                user.last_name = entry["last_name"]
                                changed = True
                            if changed:
                                users_to_update_map[user.id] = user

                    if new_users_to_create:
                        created_user_objs = CustomUser.objects.bulk_create(new_users_to_create, batch_size=500)
                        if any(u.id is None for u in created_user_objs):
                            created_user_objs = list(
                                CustomUser.objects.filter(username__in=list(created_usernames_in_sheet))
                            )
                        for u in created_user_objs:
                            existing_users[u.username] = u

                    if users_to_update_map:
                        CustomUser.objects.bulk_update(
                            list(users_to_update_map.values()),
                            ["first_name", "last_name"],
                            batch_size=500,
                        )

                    new_students_to_create = []
                    students_to_update_map = {}
                    created_regs_in_sheet = set()

                    for entry in parsed_entries:
                        mssv = entry["mssv"]
                        user = existing_users[mssv]
                        user_created = mssv in created_usernames_in_sheet
                        assigned_course_class = cached_classes.get(entry["target_cls_code"]) or course_class
                        dept_name = (
                            entry["student_class_name"]
                            or (assigned_course_class.class_name if assigned_course_class else f"Lớp CNTT_{batch.batch_code}")
                        )

                        student = existing_students.get(mssv) or existing_students_by_uid.get(user.id)
                        std_created = False
                        if student is None and mssv not in created_regs_in_sheet:
                            student = Student(
                                user=user,
                                registration_no=mssv,
                                department=dept_name,
                                course_class=assigned_course_class,
                                academic_batch=batch,
                                batch_no=entry["student_class_name"],
                                phone_number=entry["phone_number"],
                                education_program=entry["student_edu"],
                            )
                            new_students_to_create.append(student)
                            existing_students[mssv] = student
                            existing_students_by_uid[user.id] = student
                            created_regs_in_sheet.add(mssv)
                            std_created = True
                        elif student is not None:
                            student.user = user
                            student.academic_batch = batch
                            if assigned_course_class:
                                student.course_class = assigned_course_class
                            if dept_name:
                                student.department = dept_name
                            if entry["student_class_name"]:
                                student.batch_no = entry["student_class_name"]
                            if entry["phone_number"]:
                                student.phone_number = entry["phone_number"]
                            student.education_program = entry["student_edu"]
                            if student.id is not None:
                                students_to_update_map[student.id] = student

                        action_status = "created" if (user_created or (mssv in created_regs_in_sheet and std_created)) else "updated"
                        if action_status == "created":
                            created_count += 1
                        else:
                            updated_count += 1

                        created_accounts.append({
                            "id": user.id,
                            "username": mssv,
                            "full_name": f"{entry['last_name']} {entry['first_name']}".strip(),
                            "email": entry["email"],
                            "role": "student",
                            "major": entry["detected_major"],
                            "program_type": program_type,
                            "education_program": entry["student_edu"],
                            "class_name": dept_name,
                            "plain_password": entry["plain_password"] if user_created else "(Không đổi)",
                            "status": action_status,
                        })

                        # Prevent duplicate creation if the same MSSV appears twice in the same sheet
                        if user_created:
                            created_usernames_in_sheet.discard(mssv)

                    if new_students_to_create:
                        created_std_objs = Student.objects.bulk_create(new_students_to_create, batch_size=500)
                        if any(s.id is None for s in created_std_objs):
                            for s in Student.objects.filter(registration_no__in=[x.registration_no for x in new_students_to_create]):
                                existing_students[s.registration_no] = s
                                existing_students_by_uid[s.user_id] = s

                    if students_to_update_map:
                        Student.objects.bulk_update(
                            list(students_to_update_map.values()),
                            ["user", "academic_batch", "course_class", "department", "batch_no", "phone_number", "education_program"],
                            batch_size=500,
                        )
            except Exception as ex:
                errors.append(f"Sheet '{sheet_name}': {str(ex)}")
                skipped_count += len(parsed_entries)

        # Nếu không import được dòng nào -> báo rõ nguyên nhân để Admin không bị "im lặng"
        if total_count == 0:
            if not errors:
                errors.append(
                    "File Excel không có dòng dữ liệu sinh viên nào. "
                    "Vui lòng kiểm tra lại nội dung file hoặc tải file mẫu từ nút 'Tải mẫu Import'."
                )
            else:
                errors.insert(0, (
                    "⚠️ KHÔNG import được dòng dữ liệu nào. "
                    "Vui lòng kiểm tra các lỗi bên dưới, hoặc tải file mẫu chuẩn từ nút 'Tải mẫu Import' "
                    "để đảm bảo định dạng cột (Mã sinh viên = 9 chữ số) đúng."
                ))

        # Delete unused placeholder sheet classes if specific classes were created with students
        try:
            placeholder_codes = [
                "Sheet1", "Sheet 1", "Trang 1", "DS_Sinh_Vien", "dssv", "DS_Sinh_Vien ", "DanhSach",
                "Danh_Sach_Sinh_Vien", "danh_sach_sinh_vien", "DanhSachSinhVien", "Danh_sach_sinh_vien"
            ]
            CourseClass.objects.filter(
                batch=batch,
                students__isnull=True
            ).filter(
                Q(class_code__in=placeholder_codes) |
                Q(class_code__icontains="sheet") |
                Q(class_code__icontains="dssv") |
                Q(class_code__icontains="danh_sach") |
                Q(class_code__icontains="danhsach") |
                Q(class_code__icontains="sinh_vien") |
                Q(class_code__icontains="sinhvien") |
                Q(class_code__icontains="student")
            ).delete()
        except Exception:
            pass

        # Invalidate related caches immediately
        try:
            from django.core.cache import cache
            cache.delete("admin_academic_batches_list")
            cache.delete("admin_security_metrics_overview")
            cache.delete("admin_user_summary_counts")
        except Exception:
            pass

        return {
            "success": True,
            "total": total_count,
            "created": created_count,
            "updated": updated_count,
            "skipped": skipped_count,
            "errors": errors,
            "created_accounts": created_accounts
        }

    @staticmethod
    def generate_student_template():
        """
        Generate Excel template for importing UTC students.
        """
        wb = openpyxl.Workbook()
        ws = wb.active
        if ws is None:
            ws = wb.create_sheet()
        ws.title = "DS_Sinh_Vien"

        header_fill = PatternFill(start_color="0284C7", end_color="0284C7", fill_type="solid")
        header_font = Font(name="Arial", size=11, bold=True, color="FFFFFF")
        border = Border(
            left=Side(style='thin', color='D0D5DD'),
            right=Side(style='thin', color='D0D5DD'),
            top=Side(style='thin', color='D0D5DD'),
            bottom=Side(style='thin', color='D0D5DD')
        )

        headers = [
            "STT",
            "Mã sinh viên (MSSV) *",
            "Họ đệm *",
            "Tên *",
            "Ngành (CNTT/KHMT) *",
            "Lớp sinh hoạt *",
            "Số điện thoại",
            "Email"
        ]

        ws.append(headers)
        for col_num in range(1, len(headers) + 1):
            cell = ws.cell(1, col_num)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        sample_rows = [
            [1, "201200101", "Nguyễn Văn", "An", "CNTT", "CNTT 1 - K62", "0912345671", "201200101@lms.utc.edu.vn"],
            [2, "201200102", "Trần Thị", "Bình", "CNTT", "CNTT Việt Anh - K62", "0912345672", "201200102@lms.utc.edu.vn"],
            [3, "201200103", "Lê Hoàng", "Cường", "KHMT", "KHMT 1 - K62", "0912345673", "201200103@lms.utc.edu.vn"],
            [4, "201200104", "Phạm Minh", "Đức", "CNTT", "CNTT 2 - K62", "0912345674", "201200104@lms.utc.edu.vn"],
        ]

        for row in sample_rows:
            ws.append(row)

        for row in ws.iter_rows(min_row=2, max_row=len(sample_rows) + 1, min_col=1, max_col=len(headers)):
            for cell in row:
                cell.font = Font(name="Arial", size=10)
                cell.border = border
                if cell.column in [1, 2, 5]:
                    cell.alignment = Alignment(horizontal="center", vertical="center")

        ws.column_dimensions["A"].width = 8
        ws.column_dimensions["B"].width = 25
        ws.column_dimensions["C"].width = 20
        ws.column_dimensions["D"].width = 15
        ws.column_dimensions["E"].width = 22
        ws.column_dimensions["F"].width = 25
        ws.column_dimensions["G"].width = 18
        ws.column_dimensions["H"].width = 30

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return buffer

    @staticmethod
    def generate_supervisor_template():
        """
        Generate Excel template for importing UTC supervisors.
        """
        wb = openpyxl.Workbook()
        ws = wb.active
        if ws is None:
            ws = wb.create_sheet()
        ws.title = "DS_Giang_Vien"

        header_fill = PatternFill(start_color="0284C7", end_color="0284C7", fill_type="solid")
        header_font = Font(name="Arial", size=11, bold=True, color="FFFFFF")
        border = Border(
            left=Side(style='thin', color='D0D5DD'),
            right=Side(style='thin', color='D0D5DD'),
            top=Side(style='thin', color='D0D5DD'),
            bottom=Side(style='thin', color='D0D5DD')
        )

        headers = [
            "STT",
            "Mã giảng viên *",
            "Họ đệm *",
            "Tên *",
            "Học hàm / Học vị",
            "Bộ môn *",
            "Email *",
            "Số điện thoại",
            "Hướng nghiên cứu",
        ]

        ws.append(headers)
        for col_num in range(1, len(headers) + 1):
            cell = ws.cell(1, col_num)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        sample_rows = [
            [1, "GV001", "Nguyễn Văn", "Bình", "TS.", "Công nghệ phần mềm", "binh.nv@utc.edu.vn", "0912000001", "AI, Web Engineering"],
            [2, "GV002", "Trần Thị", "Hương", "PGS.TS.", "Hệ thống thông tin", "huong.tt@utc.edu.vn", "0912000002", "Data Science, Database"],
        ]

        for row in sample_rows:
            ws.append(row)

        for row in ws.iter_rows(min_row=2, max_row=len(sample_rows) + 1, min_col=1, max_col=len(headers)):
            for cell in row:
                cell.font = Font(name="Arial", size=10)
                cell.border = border
                if cell.column in [1, 2, 5]:
                    cell.alignment = Alignment(horizontal="center", vertical="center")

        widths = [8, 18, 20, 14, 18, 24, 28, 16, 30]
        for idx, width in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = width

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return buffer

    @staticmethod
    def generate_sample_roster():
        """
        Sinh file Excel danh sách sinh viên MẪU (nhiều lớp, có dữ liệu đầy đủ)
        để Admin dùng ngay cho việc test chức năng Import.

        File gồm nhiều sheet mô phỏng danh sách theo lớp học phần UTC:
        - Các sheet lớp: có dòng "Học phần: ..." ở trên + tiêu đề bảng ở dòng 3
          (mô phỏng file xuất từ Cổng đào tạo UTC).
        - Sheet "Danh_Sach_Sinh_Vien": tiêu đề ngay dòng 1 (định dạng file export mẫu).

        MSSV sinh ra luôn là 9 chữ số và KHÔNG trùng với dữ liệu đang có trong
        hệ thống (dùng tiền tố 241/242 tương ứng CNTT/KHMT).
        """
        import random

        # Tiền tố MSSV: 241 = CNTT, 242 = KHMT (tránh trùng dữ liệu đang có)
        # MSSV UTC = 9 chữ số = 4 chữ tiền tố + 5 chữ số thứ tự.
        class_specs = [
            ("CNTT1 - K62", "CNTT1 - K62", 18, "CNTT", False, "2411"),
            ("CNTT2 - K62", "CNTT2 - K62", 16, "CNTT", False, "2412"),
            ("CNTT3 - K62", "CNTT3 - K62", 15, "CNTT", False, "2413"),
            ("CNTT Việt Anh - K62", "CNTT Việt Anh - K62", 10, "CNTT", False, "2414"),
            ("CNTT Kỹ sư 1 - K62", "CNTT Kỹ sư 1 - K62", 12, "CNTT", True, "2415"),
            ("CNTT Kỹ sư 2 - K62", "CNTT Kỹ sư 2 - K62", 11, "CNTT", True, "2416"),
            ("KHMT1 - K62", "KHMT1 - K62", 14, "KHMT", False, "2421"),
            ("KHMT2 - K62", "KHMT2 - K62", 12, "KHMT", False, "2422"),
        ]

        ho_list = [
            "Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Phan", "Vũ", "Võ", "Đặng", "Bùi",
            "Đỗ", "Hồ", "Ngô", "Dương", "Lý", "Đinh", "Trịnh", "Cao", "Mai", "Trương",
            "Tạ", "Hà", "Kiều", "Lương", "Chu", "Tô", "Đoàn", "Lâm", "Hứa", "Vương",
        ]
        ten_list = [
            "Văn An", "Thị Bình", "Hoàng Cường", "Minh Đức", "Thị Hà", "Quốc Huy",
            "Ngọc Lan", "Thu Trang", "Đình Nam", "Hải Phong", "Mai Phương", "Quỳnh Nhi",
            "Thành Long", "Khánh Linh", "Gia Bảo", "Phương Chi", "Tuấn Kiệt", "Thùy Dung",
            "Hoài An", "Hữu Phước", "Diệu Linh", "Vĩnh Phú", "Thanh Tùng", "Như Ý",
            "Đông Triều", "Bảo Châu", "Khắc Duy", "Hoài Thu", "Trọng Nghĩa", "Mỹ Duyên",
        ]
        ten_nam_list = [
            "Văn An", "Hoàng Cường", "Minh Đức", "Quốc Huy", "Đình Nam", "Hải Phong",
            "Thành Long", "Gia Bảo", "Tuấn Kiệt", "Hoài An", "Hữu Phước", "Vĩnh Phú",
            "Thanh Tùng", "Đông Triều", "Khắc Duy", "Trọng Nghĩa", "Quang Huy", "Văn Kiên",
            "Trung Kiên", "Đức Anh", "Ngọc Bảo", "Hải Đăng", "Gia Huy", "Trí Thức",
        ]

        headers = [
            "STT",
            "Mã sinh viên (MSSV) *",
            "Họ đệm *",
            "Tên *",
            "Ngành (CNTT/KHMT) *",
            "Lớp sinh hoạt *",
            "Hệ đào tạo",
            "Số điện thoại",
            "Email",
        ]
        widths = [8, 24, 20, 16, 22, 26, 14, 16, 30]

        header_fill = PatternFill(start_color="0284C7", end_color="0284C7", fill_type="solid")
        header_font = Font(name="Arial", size=11, bold=True, color="FFFFFF")
        border = Border(
            left=Side(style='thin', color='D0D5DD'),
            right=Side(style='thin', color='D0D5DD'),
            top=Side(style='thin', color='D0D5DD'),
            bottom=Side(style='thin', color='D0D5DD')
        )
        body_font = Font(name="Arial", size=10)

        random.seed(20261106)
        wb = openpyxl.Workbook()
        wb.remove(wb.active)

        def _style_header(ws, row_idx):
            for c, h in enumerate(headers, start=1):
                cell = ws.cell(row_idx, c, h)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.row_dimensions[row_idx].height = 32

        def _style_body(ws, row_idx, values):
            for c, v in enumerate(values, start=1):
                cell = ws.cell(row_idx, c, v)
                cell.font = body_font
                cell.border = border
                if c in (1, 2, 5, 7):
                    cell.alignment = Alignment(horizontal="center", vertical="center")

        def _make_row(stt, mssv, lop_name, nganh, la_ky_su):
            is_nam = random.random() < 0.55
            return [
                stt,
                mssv,
                random.choice(ho_list),
                random.choice(ten_nam_list if is_nam else ten_list),
                nganh,
                lop_name,
                "Kỹ sư" if la_ky_su else "Cử nhân",
                f"09{random.randint(10, 99)}{random.randint(100000, 999999)}",
                f"{mssv}@sv.utc.edu.vn",
            ]

        # --- Các sheet theo lớp học phần (mô phỏng file Cổng đào tạo UTC) ---
        for idx, (sheet_name, lop_name, so_sv, nganh, la_ky_su, prefix) in enumerate(class_specs):
            ws = wb.create_sheet(title=sheet_name[:31])

            hoc_phan = "Học phần: Đồ án tốt nghiệp"
            if la_ky_su:
                hoc_phan += " Kỹ sư"
            hoc_phan += f" CNTT-{idx + 1}-1-26(N{idx + 1:02d}).DA"
            ws.cell(1, 1, hoc_phan)
            ws.cell(1, 1).font = Font(name="Arial", size=11, bold=True, italic=True, color="475569")

            header_row = 3
            _style_header(ws, header_row)

            for i in range(so_sv):
                mssv = f"{prefix}{i + 1:05d}"
                _style_body(ws, header_row + i + 1, _make_row(i + 1, mssv, lop_name, nganh, la_ky_su))

            for c_idx, w in enumerate(widths, start=1):
                ws.column_dimensions[chr(64 + c_idx)].width = w

        # --- Sheet tổng hợp: header ngay dòng 1 (định dạng file export mẫu) ---
        ws_sum = wb.create_sheet(title="Danh_Sach_Sinh_Vien")
        _style_header(ws_sum, 1)
        stt = 0
        for (_s, lop_name, so_sv, nganh, la_ky_su, prefix) in class_specs:
            for i in range(so_sv):
                stt += 1
                mssv = f"{prefix}{1000 + i + 1:05d}"
                _style_body(ws_sum, 1 + stt, _make_row(stt, mssv, lop_name, nganh, la_ky_su))
        for c_idx, w in enumerate(widths, start=1):
            ws_sum.column_dimensions[chr(64 + c_idx)].width = w

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return buffer

    @staticmethod
    def export_users_to_excel(users_queryset, role="all"):
        """
        Export filtered users to Excel file.
        """
        wb = openpyxl.Workbook()
        ws = wb.active
        if ws is None:
            ws = wb.create_sheet()
        ws.title = "Danh_Sach_Tai_Khoan"

        header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
        header_font = Font(name="Arial", size=11, bold=True, color="FFFFFF")
        border = Border(
            left=Side(style='thin', color='E2E8F0'),
            right=Side(style='thin', color='E2E8F0'),
            top=Side(style='thin', color='E2E8F0'),
            bottom=Side(style='thin', color='E2E8F0')
        )

        headers = [
            "STT",
            "Tên đăng nhập (Username)",
            "Họ và tên",
            "Vai trò",
            "Ngành / Đơn vị",
            "Lớp / Bộ môn",
            "Khóa học / Đợt ĐATN",
            "GVHD / Đề tài",
            "Email",
            "Số điện thoại",
            "Trạng thái"
        ]

        ws.append(headers)
        for col_num in range(1, len(headers) + 1):
            cell = ws.cell(1, col_num)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")

        stt = 1
        for user in users_queryset:
            full_name = user.get_full_name() or user.username
            role_display = {
                "student": "Sinh viên",
                "supervisor": "GV hướng dẫn",
                "committee_member": "Ủy viên HĐ",
                "external_examiner": "Cán bộ ngoài",
                "admin": "Quản trị viên"
            }.get(user.user_type, user.user_type)

            major_display = ""
            class_dept = ""
            batch_display = ""
            spv_topic = ""
            phone = ""

            if user.user_type == "student":
                std = getattr(user, "admin_student_profile", None)
                if std:
                    phone = std.phone_number or ""
                    class_dept = std.department or (std.course_class.class_name if std.course_class else "")
                    batch_display = std.academic_batch.batch_name if std.academic_batch else ""
                    if std.course_class and std.course_class.program_type == "KHMT":
                        major_display = "KHMT"
                    else:
                        major_display = "CNTT"

                    proj = getattr(std, "graduation_project", None)
                    if proj and proj.supervisor:
                        spv_topic = f"GVHD: {proj.supervisor.user.get_full_name()}"
            elif user.user_type == "supervisor":
                spv = getattr(user, "admin_supervisor_profile", None)
                if spv:
                    prefix = f"{spv.academic_title} " if spv.academic_title else ""
                    full_name = f"{prefix}{full_name}"
                    class_dept = spv.department_name or ""
                    phone = spv.phone_number or ""
                    major_display = "Giảng viên UTC"

            row_data = [
                stt,
                user.username,
                full_name,
                role_display,
                major_display,
                class_dept,
                batch_display,
                spv_topic,
                user.email,
                phone,
                "Hoạt động" if user.is_active else "Vô hiệu hóa"
            ]
            ws.append(row_data)
            stt += 1

        for row in ws.iter_rows(min_row=2, max_row=ws.max_row, min_col=1, max_col=len(headers)):
            for cell in row:
                cell.font = Font(name="Arial", size=10)
                cell.border = border
                if cell.column in [1, 2, 4, 5, 7, 11]:
                    cell.alignment = Alignment(horizontal="center", vertical="center")

        ws.column_dimensions["A"].width = 8
        ws.column_dimensions["B"].width = 25
        ws.column_dimensions["C"].width = 24
        ws.column_dimensions["D"].width = 18
        ws.column_dimensions["E"].width = 20
        ws.column_dimensions["F"].width = 24
        ws.column_dimensions["G"].width = 22
        ws.column_dimensions["H"].width = 25
        ws.column_dimensions["I"].width = 28
        ws.column_dimensions["J"].width = 18
        ws.column_dimensions["K"].width = 16

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return buffer

    @staticmethod
    def export_students_import_format(batch_id):
        """
        Export danh sách sinh viên thuộc Đợt ĐATN ra file Excel có định dạng CỘT giống 100% file lúc Import.
        Người dùng có thể xuất file, chỉnh sửa và import ngược lại hệ thống mà không bị lỗi.
        """
        try:
            batch = AcademicBatch.objects.get(id=batch_id)
        except AcademicBatch.DoesNotExist:
            batch = AcademicBatch.objects.filter(is_active=True).first()

        wb = openpyxl.Workbook()
        ws = wb.active
        if ws is None:
            ws = wb.create_sheet()
        ws.title = "Danh_Sach_Sinh_Vien"

        header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
        header_font = Font(name="Arial", size=11, bold=True, color="FFFFFF")
        border = Border(
            left=Side(style='thin', color='D0D5DD'),
            right=Side(style='thin', color='D0D5DD'),
            top=Side(style='thin', color='D0D5DD'),
            bottom=Side(style='thin', color='D0D5DD')
        )

        headers = [
            "STT",
            "Mã sinh viên (MSSV) *",
            "Họ đệm *",
            "Tên *",
            "Ngành (CNTT/KHMT) *",
            "Lớp sinh hoạt *",
            "Hệ đào tạo",
            "Số điện thoại",
            "Email"
        ]

        ws.append(headers)
        for col_num in range(1, len(headers) + 1):
            cell = ws.cell(1, col_num)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        students_qs = Student.objects.filter(academic_batch=batch).select_related("user", "course_class").order_by("registration_no") if batch else Student.objects.none()

        stt = 1
        for s in students_qs:
            user = s.user
            first_n = user.first_name or ""
            last_n = user.last_name or ""
            if not first_n and not last_n:
                parts = (user.get_full_name() or user.username).split()
                if len(parts) > 1:
                    first_n = parts[-1]
                    last_n = " ".join(parts[:-1])
                else:
                    first_n = user.username

            c_name = ""
            if s.course_class:
                c_name = s.course_class.class_name
            elif s.department:
                c_name = s.department
            elif s.batch_no:
                c_name = s.batch_no

            major_val = "CNTT"
            if s.course_class and s.course_class.program_type == "KHMT":
                major_val = "KHMT"
            elif s.department and "KHMT" in s.department.upper():
                major_val = "KHMT"

            edu_val = "Kỹ sư" if s.education_program == "ENGINEER" else "Cử nhân"

            row = [
                stt,
                s.registration_no,
                last_n,
                first_n,
                major_val,
                c_name,
                edu_val,
                s.phone_number or "",
                user.email or f"{s.registration_no}@sv.utc.edu.vn"
            ]
            ws.append(row)
            stt += 1

        for row in ws.iter_rows(min_row=2, max_row=max(2, ws.max_row), min_col=1, max_col=len(headers)):
            for cell in row:
                cell.font = Font(name="Arial", size=10)
                cell.border = border
                if cell.column in [1, 2, 5, 7]:
                    cell.alignment = Alignment(horizontal="center", vertical="center")

        ws.column_dimensions["A"].width = 8
        ws.column_dimensions["B"].width = 24
        ws.column_dimensions["C"].width = 20
        ws.column_dimensions["D"].width = 15
        ws.column_dimensions["E"].width = 22
        ws.column_dimensions["F"].width = 25
        ws.column_dimensions["G"].width = 16
        ws.column_dimensions["H"].width = 18
        ws.column_dimensions["I"].width = 32

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return buffer

    @staticmethod
    def import_eligibility_from_excel(file_obj, batch_id):
        """
        Giai đoạn 4: Import kết quả xét điều kiện làm đồ án (GPA, số tín chỉ nợ, kết luận Đủ / Không đủ).
        """
        try:
            batch = AcademicBatch.objects.get(id=batch_id)
        except AcademicBatch.DoesNotExist:
            return {"success": False, "error": f"Không tìm thấy đợt ID {batch_id}."}

        try:
            wb = openpyxl.load_workbook(file_obj, data_only=True)
            ws = wb.active
        except Exception as ex:
            return {"success": False, "error": f"Lỗi đọc file Excel: {str(ex)}"}

        total = 0
        eligible_count = 0
        ineligible_count = 0
        updated_projects = []

        header_row = 1
        col_mssv = None
        col_gpa = None
        col_credits = None
        col_verdict = None
        col_reason = None

        for r in range(1, min(10, ws.max_row + 1)):
            for c in range(1, ws.max_column + 1):
                v = str(ws.cell(r, c).value or "").strip().lower()
                if v in ["mssv", "mã sv", "mã sinh viên", "mã số sinh viên", "masv"]:
                    col_mssv = c
                    header_row = r
                elif "gpa" in v or "cpa" in v or "tích lũy" in v or "điểm tl" in v:
                    col_gpa = c
                elif "nợ" in v or "tín chỉ nợ" in v or "tc nợ" in v or "debt" in v:
                    col_credits = c
                elif v in ["kết luận", "điều kiện", "kết quả", "trạng thái"]:
                    col_verdict = c
                elif v in ["lý do", "ghi chú"]:
                    col_reason = c

        if not col_mssv:
            col_mssv = 1  # fallback cột 1

        protected_statuses = (
            "DEFENSE_READY", "WAITING", "DEFENDING", "DEFENDED",
            "PASSED", "FAILED", "DEFERRED", "DISQUALIFIED",
        )
        from .batch_progress import DB_STAGE_TO_NUMBER

        with transaction.atomic():
            for r in range(header_row + 1, ws.max_row + 1):
                mssv_val = ws.cell(r, col_mssv).value
                if mssv_val is None or str(mssv_val).strip() == "":
                    continue
                mssv = re.sub(r"\.0$", "", str(mssv_val).strip())
                student = Student.objects.filter(academic_batch=batch, registration_no=mssv).first()
                if not student:
                    continue

                total += 1
                gpa = None
                if col_gpa and ws.cell(r, col_gpa).value not in (None, ""):
                    try:
                        gpa = float(str(ws.cell(r, col_gpa).value).replace(",", ".").strip())
                    except (TypeError, ValueError):
                        gpa = None

                debt_cred = 0
                if col_credits and ws.cell(r, col_credits).value not in (None, ""):
                    try:
                        debt_cred = int(float(str(ws.cell(r, col_credits).value).strip()))
                    except (TypeError, ValueError):
                        debt_cred = 0

                verdict_str = ""
                if col_verdict and ws.cell(r, col_verdict).value:
                    verdict_str = str(ws.cell(r, col_verdict).value).strip().lower()

                reason_str = ""
                if col_reason and ws.cell(r, col_reason).value:
                    reason_str = str(ws.cell(r, col_reason).value).strip()

                # Quy chế UTC thống nhất: Nợ < 10 TC VÀ (CPA >= 2.0 nếu có điểm CPA)
                cpa_ok = True if gpa is None else (gpa >= 2.0)
                is_eligible = (debt_cred < 10) and cpa_ok
                if any(k in verdict_str for k in ("không", "khong", "trượt", "truot", "loại", "loai", "fail")):
                    is_eligible = False

                if is_eligible:
                    status_val = "ELIGIBLE"
                    if not reason_str:
                        reason_str = f"Nợ {debt_cred} tín chỉ (< 10 TC) - Đủ điều kiện chuyển sang bước giao task đồ án"
                    eligible_count += 1
                else:
                    status_val = "INELIGIBLE"
                    if not reason_str:
                        if not cpa_ok:
                            reason_str = f"CPA {gpa} (< 2.0 theo quy định), chờ Ban Chủ nhiệm Khoa xét Force Approve hoặc Loại khỏi đợt"
                        else:
                            reason_str = f"Nợ {debt_cred} tín chỉ (>= 10 TC theo quy định), chờ Ban Chủ nhiệm Khoa xét Force Approve hoặc Loại khỏi đợt"
                    ineligible_count += 1

                proj = getattr(student, "graduation_project", None)
                if proj:
                    if gpa is not None:
                        proj.gpa_score = gpa
                    proj.debt_credits = debt_cred
                    proj.initial_eligibility = status_val
                    proj.ineligibility_reason = reason_str

                    # Không ghi đè trạng thái đồ án đã sang GĐ6 / kết thúc / bảo lưu / bị loại
                    if proj.status not in protected_statuses:
                        if is_eligible:
                            proj.status = "IN_PROGRESS"
                        elif proj.status == "IN_PROGRESS":
                            proj.status = "OUTLINE_APPROVED"

                    proj.save(update_fields=["gpa_score", "debt_credits", "initial_eligibility", "ineligibility_reason", "status"])

                    updated_projects.append({
                        "student_name": student.user.get_full_name(),
                        "registration_no": mssv,
                        "gpa": gpa if gpa is not None else proj.gpa_score,
                        "debt_credits": debt_cred,
                        "status": status_val,
                        "project_status": proj.status,
                        "reason": reason_str
                    })

            # Không kéo lùi giai đoạn đợt nếu đợt đã ở GĐ4 trở lên
            if DB_STAGE_TO_NUMBER.get(batch.current_stage, 1) < 4:
                batch.current_stage = "PHASE_4_ELIGIBILITY"
                batch.save(update_fields=["current_stage"])

        return {
            "success": True,
            "total_processed": total,
            "eligible_count": eligible_count,
            "ineligible_count": ineligible_count,
            "updated_list": updated_projects
        }

    @staticmethod
    def import_final_academic_status(file_obj, batch_id):
        """
        Giai đoạn 6: Import rà soát điều kiện học vụ cuối (Chuẩn đầu ra ngoại ngữ, công nợ học phí, v.v.).
        """
        try:
            batch = AcademicBatch.objects.get(id=batch_id)
        except AcademicBatch.DoesNotExist:
            return {"success": False, "error": f"Không tìm thấy đợt ID {batch_id}."}

        try:
            wb = openpyxl.load_workbook(file_obj, data_only=True)
            ws = wb.active
        except Exception as ex:
            return {"success": False, "error": f"Lỗi đọc file: {str(ex)}"}

        total = 0
        eligible_count = 0
        ineligible_count = 0
        updated = []

        header_row = 1
        col_mssv = None
        col_status = None
        col_note = None
        for r in range(1, min(10, ws.max_row + 1)):
            for c in range(1, ws.max_column + 1):
                v = str(ws.cell(r, c).value or "").strip().lower()
                if v in ("mssv", "mã sv", "mã sinh viên", "mã số sinh viên", "masv") or "mã sinh viên" in v or "mssv" in v:
                    col_mssv = c
                    header_row = r
                elif any(k in v for k in ("trạng thái", "kết quả", "kết luận", "điều kiện", "status")):
                    col_status = c
                elif any(k in v for k in ("ghi chú", "lý do", "note")):
                    col_note = c

        protected_eligible = ("WAITING", "DEFENDING", "DEFENDED", "PASSED", "FAILED", "DEFERRED", "DISQUALIFIED")
        protected_ineligible = ("DEFENDING", "DEFENDED", "PASSED", "FAILED")

        with transaction.atomic():
            for r in range(header_row + 1, ws.max_row + 1):
                if col_mssv:
                    mssv_cell = ws.cell(r, col_mssv).value
                else:
                    c1 = ws.cell(r, 1).value
                    c2 = ws.cell(r, 2).value
                    c1_str = re.sub(r"\.0$", "", str(c1).strip()) if c1 is not None else ""
                    c2_str = re.sub(r"\.0$", "", str(c2).strip()) if c2 is not None else ""
                    # Tránh đọc nhầm cột STT (1, 2, 3...) khi cột 2 mới là MSSV
                    if c2_str and len(c2_str) >= 5 and (not c1_str or (c1_str.isdigit() and len(c1_str) <= 4)):
                        mssv_cell = c2
                    else:
                        mssv_cell = c1 or c2
                if mssv_cell is None or str(mssv_cell).strip() == "":
                    continue
                mssv = re.sub(r"\.0$", "", str(mssv_cell).strip())
                student = Student.objects.filter(academic_batch=batch, registration_no=mssv).first()
                if not student:
                    continue

                proj = getattr(student, "graduation_project", None)
                if not proj:
                    continue

                status_col_idx = col_status or (3 if (col_mssv or 1) <= 2 else col_mssv + 1)
                note_col_idx = col_note or (status_col_idx + 1)
                status_raw = str(ws.cell(r, status_col_idx).value or "Đủ").strip().lower()
                note = str(ws.cell(r, note_col_idx).value or "").strip()

                is_ok = not any(
                    k in status_raw
                    for k in ("không", "khong", "chưa", "chua", "trượt", "truot", "fail", "loại", "loai")
                )
                total += 1

                if is_ok:
                    eligible_count += 1
                    proj.final_academic_eligibility = "ELIGIBLE"
                    proj.final_academic_notes = note
                    if proj.supervisor_defense_confirmed or proj.is_eligible_for_defense:
                        proj.is_eligible_for_defense = True
                        if proj.status not in protected_eligible:
                            proj.status = "DEFENSE_READY"
                else:
                    ineligible_count += 1
                    proj.final_academic_eligibility = "INELIGIBLE"
                    proj.final_academic_notes = note or "Chưa đạt chuẩn đầu ra ngoại ngữ hoặc nợ học phí"
                    if proj.status not in protected_ineligible:
                        proj.deferral_status = "REQUESTED"
                        proj.deferral_reason = proj.final_academic_notes

                proj.save()
                updated.append({
                    "registration_no": mssv,
                    "student_name": student.user.get_full_name(),
                    "final_academic": proj.final_academic_eligibility,
                    "deferral_status": proj.deferral_status,
                    "status": proj.status
                })

        return {
            "success": True,
            "total": total,
            "eligible_count": eligible_count,
            "ineligible_count": ineligible_count,
            "results": updated
        }
