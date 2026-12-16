package org.lessoncraft;

import jakarta.annotation.PostConstruct;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.*;
import java.util.function.Supplier;
import java.util.stream.Collectors;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@Service
class SchoolExams {
    private final JdbcTemplate db;
    private final RecordStore store;
    private final SchoolClasses classes;
    private final TransactionTemplate transactions;

    SchoolExams(JdbcTemplate db, RecordStore store, SchoolClasses classes, TransactionTemplate transactions) {
        this.db = db;
        this.store = store;
        this.classes = classes;
        this.transactions = transactions;
    }

    @PostConstruct
    void initialize() {
        db.execute("""
            CREATE TABLE IF NOT EXISTS school_exam (
                id CHAR(36) PRIMARY KEY,
                term VARCHAR(80) NOT NULL,
                grade VARCHAR(64) NOT NULL,
                name VARCHAR(160) NOT NULL,
                UNIQUE (term, grade, name)
            ) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin
            """);
        db.execute("""
            CREATE TABLE IF NOT EXISTS school_exam_subject (
                id CHAR(36) PRIMARY KEY,
                exam_id CHAR(36) NOT NULL,
                name VARCHAR(80) NOT NULL,
                max_score DECIMAL(5,2) NOT NULL,
                UNIQUE (exam_id, name),
                FOREIGN KEY (exam_id) REFERENCES school_exam(id)
            ) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin
            """);
        db.execute("""
            CREATE TABLE IF NOT EXISTS school_exam_publication (
                exam_id CHAR(36) PRIMARY KEY,
                published_at VARCHAR(40) NOT NULL,
                publisher_id VARCHAR(64) NOT NULL,
                publisher_name VARCHAR(100) NOT NULL,
                FOREIGN KEY (exam_id) REFERENCES school_exam(id)
            ) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin
            """);
        transactions.executeWithoutResult(status -> migrateLegacyGrades());
    }

    private void migrateLegacyGrades() {
        db.queryForObject("SELECT id FROM work_record WHERE bucket='system' AND id='seed' FOR UPDATE", String.class);
        if (store.find("system", "exam-catalog-v1").isPresent()) return;
        Map<String, String> studentGrades = new HashMap<>();
        for (var student : store.list("students")) studentGrades.put(text(student, "id"), text(student, "grade"));

        Map<ExamKey, Map<String, Subject>> subjectsByExam = new LinkedHashMap<>();
        List<Map<String, Object>> grades = store.list("grades");
        for (var grade : grades) {
            if (grade.containsKey("remedialId")) continue;
            ExamKey key = legacyKey(grade, studentGrades);
            String name = text(grade, "subject");
            // 旧档仍可查阅。只有可明确定位考试与科目的普通成绩才进入新字典。
            if (!valid(key.term(), 80) || !valid(key.grade(), 64) || !valid(key.name(), 160) || !valid(name, 80)) continue;
            subjectsByExam.computeIfAbsent(key, ignored -> new LinkedHashMap<>())
                .computeIfAbsent(name, label -> new Subject(uuid(), label, BigDecimal.valueOf(100)));
        }
        Map<ExamKey, String> examIds = new HashMap<>();
        subjectsByExam.forEach((key, subjects) -> {
            String id = uuid();
            insert(new Exam(id, key.term(), key.grade(), key.name(), List.copyOf(subjects.values()), null));
            examIds.put(key, id);
        });
        List<Object[]> links = new ArrayList<>();
        for (var grade : grades) {
            if (grade.containsKey("remedialId")) continue;
            ExamKey key = legacyKey(grade, studentGrades);
            Subject subject = subjectsByExam.getOrDefault(key, Map.of()).get(text(grade, "subject"));
            if (subject != null) links.add(new Object[]{examIds.get(key), subject.id(), subject.maxScore(), grade.get("id")});
        }
        db.batchUpdate("""
            UPDATE work_record
            SET payload=JSON_SET(payload, '$.examId', ?, '$.examSubjectId', ?, '$.maxScore', ?)
            WHERE bucket='grades' AND id=?
            """, links);
        store.put("system", "exam-catalog-v1", Map.of("version", 1));
    }

    private static ExamKey legacyKey(Map<String, Object> grade, Map<String, String> studentGrades) {
        return new ExamKey(text(grade, "term"), studentGrades.getOrDefault(text(grade, "studentId"), ""), text(grade, "exam"));
    }

    List<Exam> visible(ClassScope scope) {
        List<Exam> exams = list();
        if (scope.schoolWide()) return exams;
        var classesByGrade = classes.list(scope).stream().collect(Collectors.groupingBy(SchoolClasses.SchoolClass::grade));
        List<Exam> visible = new ArrayList<>();
        for (var exam : exams) {
            var classrooms = classesByGrade.getOrDefault(exam.grade(), List.of());
            List<Subject> subjects = visibleSubjects(scope, exam, classrooms);
            if (!subjects.isEmpty()) visible.add(new Exam(exam.id(), exam.term(), exam.grade(), exam.name(), subjects, exam.publication()));
        }
        return visible;
    }

    static List<Subject> visibleSubjects(ClassScope scope, Exam exam, List<SchoolClasses.SchoolClass> classrooms) {
        if (scope.schoolWide()) return exam.subjects();
        return exam.subjects().stream().filter(subject -> classrooms.stream()
            .anyMatch(classroom -> scope.readsCourse(classroom.className(), subject.name()))).toList();
    }

    Exam create(Draft draft) {
        String term = required(draft.term(), "学期", 80);
        String grade = required(draft.grade(), "年级", 64);
        String name = required(draft.name(), "考试名称", 160);
        if (!classes.byName().values().stream().anyMatch(row -> row.grade().equals(grade)))
            throw problem(400, "该年级暂无班级，请先建班");
        if (draft.subjects() == null || draft.subjects().isEmpty() || draft.subjects().size() > 20)
            throw problem(400, "请设置 1 至 20 门考试科目");
        Set<String> names = new HashSet<>();
        List<Subject> subjects = new ArrayList<>();
        for (SubjectDraft item : draft.subjects()) {
            if (item == null) throw problem(400, "请填写科目信息");
            String subject = required(item.name(), "科目", 80);
            if (!names.add(subject)) throw problem(400, "考试科目不能重复");
            BigDecimal max = score(item.maxScore(), new BigDecimal("999.99"));
            if (max.signum() == 0) throw problem(400, "科目满分必须大于 0");
            subjects.add(new Subject(uuid(), subject, max));
        }
        Exam exam = new Exam(uuid(), term, grade, name, List.copyOf(subjects), null);
        try {
            transactions.executeWithoutResult(status -> insert(exam));
        } catch (DuplicateKeyException error) {
            throw problem(409, "该学期、年级已有同名考试");
        }
        return exam;
    }

    List<Exam> list() {
        Map<String, Exam> exams = new LinkedHashMap<>();
        db.query("""
            SELECT e.id, e.term, e.grade, e.name, s.id AS subject_id, s.name AS subject_name, s.max_score,
                   p.published_at, p.publisher_id, p.publisher_name
            FROM school_exam e JOIN school_exam_subject s ON s.exam_id=e.id
            LEFT JOIN school_exam_publication p ON p.exam_id=e.id
            ORDER BY e.term DESC, e.grade, e.name, s.name
            """, rs -> {
                String id = rs.getString("id");
                Exam exam = exams.get(id);
                if (exam == null) {
                    var publishedAt = rs.getString("published_at");
                    var publication = publishedAt == null ? null
                        : new Publication(publishedAt, rs.getString("publisher_id"), rs.getString("publisher_name"));
                    exam = new Exam(id, rs.getString("term"), rs.getString("grade"), rs.getString("name"), new ArrayList<>(), publication);
                    exams.put(id, exam);
                }
                exam.subjects().add(new Subject(rs.getString("subject_id"), rs.getString("subject_name"), rs.getBigDecimal("max_score")));
            });
        return List.copyOf(exams.values());
    }

    Publication publish(String examId, ClassScope scope) {
        if (!scope.admin()) throw problem(403, "只有管理员可以发布成绩");
        return transactions.execute(status -> {
            lockExam(examId);
            var existing = publication(examId);
            if (existing.isPresent()) return existing.get();
            if (store.examRows(examId).isEmpty()) throw problem(409, "请先录入至少一条原考成绩");
            var result = new Publication(Instant.now().toString(), scope.actorId(), scope.actorName());
            db.update("INSERT INTO school_exam_publication (exam_id, published_at, publisher_id, publisher_name) VALUES (?,?,?,?)",
                examId, result.publishedAt(), result.publisherId(), result.publisherName());
            return result;
        });
    }

    boolean published(String examId) {
        return publication(examId).isPresent();
    }

    <T> T withExamLock(String examId, Supplier<T> work) {
        return transactions.execute(status -> {
            lockExam(examId);
            return work.get();
        });
    }

    <T> T writeDrafts(Collection<String> examIds, Supplier<T> write) {
        return transactions.execute(status -> {
            var ids = new TreeSet<>(examIds);
            ids.remove("");
            // 先锁齐考试再读取发布状态，避免批次等待锁时沿用较早的事务快照。
            ids.forEach(this::lockExam);
            if (ids.stream().anyMatch(this::published)) throw publishedConflict();
            return write.get();
        });
    }

    private void lockExam(String examId) {
        if (db.queryForList("SELECT id FROM school_exam WHERE id=? FOR UPDATE", String.class, examId).isEmpty())
            throw problem(404, "找不到考试");
    }

    private Optional<Publication> publication(String examId) {
        return db.query("SELECT published_at, publisher_id, publisher_name FROM school_exam_publication WHERE exam_id=?",
            (rs, i) -> new Publication(rs.getString(1), rs.getString(2), rs.getString(3)), examId).stream().findFirst();
    }

    static ApiProblem publishedConflict() {
        return problem(409, "考试成绩已发布。已有记录请提交成绩更正申请");
    }

    Map<String, Object> grade(ClassScope scope, Map<String, Object> student, Map<String, Object> body,
                              Map<String, Object> old, List<Exam> catalog) {
        String examId = text(body, "examId").strip();
        String subjectId = text(body, "examSubjectId").strip();
        String studentGrade = text(student, "grade");
        String studentId = text(student, "id");
        Exam exam = catalog.stream().filter(item -> examId.isEmpty()
            ? item.grade().equals(studentGrade) && item.term().equals(text(body, "term").strip()) && item.name().equals(text(body, "exam").strip())
            : item.id().equals(examId)).findFirst().orElseThrow(() -> problem(400, "请先配置对应年级、学期的考试"));
        boolean editingOriginalExam = exam.id().equals(old.get("examId")) && studentId.equals(old.get("studentId"));
        if (!editingOriginalExam && !exam.grade().equals(studentGrade)) throw problem(400, "学生年级与所选考试不一致");
        Subject subject = exam.subjects().stream().filter(item -> subjectId.isEmpty()
            ? item.name().equals(text(body, "subject").strip()) : item.id().equals(subjectId))
            .findFirst().orElseThrow(() -> problem(400, "该考试没有所选科目"));
        if (old.containsKey("examSubjectId") && (!editingOriginalExam || !subject.id().equals(old.get("examSubjectId"))))
            throw problem(409, "编辑成绩只能调整考试情况与原始分");

        String source = text(body, "score").strip();
        boolean absent = "缺考".equals(source) || Boolean.TRUE.equals(body.get("absent"));
        if (absent && !source.isEmpty() && !"缺考".equals(source)) throw problem(400, "缺考时请留空原始分");
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("studentId", studentId);
        row.put("examId", exam.id());
        row.put("examSubjectId", subject.id());
        row.put("exam", exam.name());
        row.put("term", exam.term());
        row.put("subject", subject.name());
        scope.checkWrite("grades", row);
        if (exam.publication() != null) throw publishedConflict();
        row.put("maxScore", subject.maxScore());
        row.put("absent", absent);
        row.put("score", absent ? null : score(source, subject.maxScore()));
        return row;
    }

    static BigDecimal score(String source, BigDecimal max) {
        if (source != null && source.strip().matches("[0-9]{1,3}(?:\\.[0-9]{1,2})?")) {
            BigDecimal value = new BigDecimal(source.strip());
            if (value.compareTo(max) <= 0) return value;
        }
        throw problem(400, "分数须在 0 至 " + max.stripTrailingZeros().toPlainString() + " 之间，最多两位小数");
    }

    private void insert(Exam exam) {
        db.update("INSERT INTO school_exam (id, term, grade, name) VALUES (?,?,?,?)", exam.id(), exam.term(), exam.grade(), exam.name());
        db.batchUpdate("INSERT INTO school_exam_subject (id, exam_id, name, max_score) VALUES (?,?,?,?)",
            exam.subjects().stream().map(item -> new Object[]{item.id(), exam.id(), item.name(), item.maxScore()}).toList());
    }

    private static String required(String text, String label, int limit) {
        String value = text == null ? "" : text.strip();
        if (!valid(value, limit)) throw problem(400, "请填写有效的" + label);
        return value;
    }

    private static boolean valid(String text, int limit) {
        return !text.isBlank() && text.codePointCount(0, text.length()) <= limit;
    }

    private static String uuid() { return UUID.randomUUID().toString(); }

    private record ExamKey(String term, String grade, String name) { }
    record Exam(String id, String term, String grade, String name, List<Subject> subjects, Publication publication) { }
    record Publication(String publishedAt, String publisherId, String publisherName) { }
    record Subject(String id, String name, BigDecimal maxScore) { }
    record Draft(String term, String grade, String name, List<SubjectDraft> subjects) { }
    record SubjectDraft(String name, String maxScore) { }
}
