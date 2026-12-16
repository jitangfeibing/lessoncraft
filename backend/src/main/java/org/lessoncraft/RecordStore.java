package org.lessoncraft;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.annotation.PostConstruct;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.util.*;

import static org.lessoncraft.ApiProblem.problem;

@Repository
class RecordStore {
    private final JdbcTemplate db;
    private final ObjectMapper json;

    RecordStore(JdbcTemplate db, ObjectMapper json) {
        this.db = db;
        this.json = json;
    }

    @PostConstruct
    void initialize() {
        db.execute("CREATE TABLE IF NOT EXISTS work_record (bucket VARCHAR(128), id VARCHAR(64), payload JSON NOT NULL, updated_at TIMESTAMP(6) DEFAULT CURRENT_TIMESTAMP(6), PRIMARY KEY(bucket,id), INDEX ix_bucket_updated (bucket,updated_at)) CHARACTER SET utf8mb4");
        if (find("system", "seed").isPresent()) {
            migrateRecords();
            return;
        }
        seed("students", "S001", "name", "林知远", "grade", "六年级", "className", "六年级 1 班", "gender", "男", "status", "在读");
        seed("students", "S002", "name", "陈雨桐", "grade", "六年级", "className", "六年级 1 班", "gender", "女", "status", "在读");
        seed("students", "S003", "name", "周子墨", "grade", "七年级", "className", "七年级 1 班", "gender", "男", "status", "在读");
        seed("students", "S004", "name", "许晓晴", "grade", "七年级", "className", "七年级 2 班", "gender", "女", "status", "在读");
        seed("grades", "G001", "studentId", "S001", "subject", "数学", "score", 92, "term", "2026 秋季", "exam", "期中考试");
        seed("grades", "G002", "studentId", "S001", "subject", "语文", "score", 88, "term", "2026 秋季", "exam", "期中考试");
        seed("grades", "G003", "studentId", "S002", "subject", "数学", "score", 96, "term", "2026 秋季", "exam", "期中考试");
        seed("grades", "G004", "studentId", "S003", "subject", "英语", "score", 86, "term", "2026 秋季", "exam", "期中考试");
        seed("grades", "G005", "studentId", "S004", "subject", "语文", "score", 90, "term", "2026 秋季", "exam", "期中考试");
        String[] lessons = {"数学", "语文", "英语", "科学", "体育", "美术", "信息技术", "班会"};
        for (int i = 0; i < 18; i++) {
            seed("timetable", "T" + i, "className", "六年级 1 班", "day", i % 5 + 1, "period", i / 5 + 1, "subject", lessons[i % lessons.length], "teacher", i % 2 == 0 ? "周老师" : "陈老师", "room", "教学楼 201");
        }
        seed("awards", "A001", "studentId", "S001", "type", "奖励", "detail", "小组探究中主动记录测量数据", "date", "2026-11-09");
        seed("behavior", "B001", "studentId", "S002", "type", "课堂参与", "detail", "主动分享阅读心得", "date", "2026-11-10");
        seed("fitness", "F001", "studentId", "S001", "term", "2026 秋季", "type", "学期", "score", 87, "detail", "良好");
        seed("fitness", "F002", "studentId", "S003", "term", "2026 秋季", "type", "毕业", "score", 91, "detail", "优秀");
        seed("corrections", "C001", "gradeId", "G004", "score", 89, "detail", "复核后调整听力题计分", "status", "待审核");
        seed("swaps", "W001", "slotId", "T0", "targetId", "T1", "detail", "教师调研活动，申请交换课次", "status", "待审核");
        seed("remedial", "R001", "studentId", "S003", "subject", "英语", "type", "补考", "detail", "缺考补录", "status", "待处理");
        seed("accounts", "teacher", "name", "周老师", "role", "教师", "status", "启用");
        seed("accounts", "admin", "name", "林主任", "role", "管理员", "status", "启用");
        seed("system", "seed", "version", 1);
        migrateRecords();
    }

    private void migrateRecords() {
        if (find("system", "record-fields-v2").isPresent()) return;
        // 旧课表默认为原演示学期的每周课次，学生保留原有编号作为学号。
        list("students").forEach(row -> {
            row.putIfAbsent("studentNo", row.get("id"));
            put("students", row.get("id").toString(), row);
        });
        list("timetable").forEach(row -> {
            row.putIfAbsent("term", "2026 秋季");
            row.putIfAbsent("weekFrom", 1);
            row.putIfAbsent("weekTo", 20);
            row.putIfAbsent("parity", "每周");
            put("timetable", row.get("id").toString(), row);
        });
        list("remedial").forEach(row -> {
            row.putIfAbsent("term", "2026 秋季");
            row.putIfAbsent("exam", "期中考试");
            put("remedial", row.get("id").toString(), row);
        });
        list("fitness").forEach(row -> {
            row.putIfAbsent("level", row.get("score") instanceof Number score ? SchoolRecords.fitnessLevel(score.doubleValue()) : "缺测");
            if ("毕业".equals(row.get("type"))) row.putIfAbsent("graduationYear", 2026);
            put("fitness", row.get("id").toString(), row);
        });
        seed("system", "record-fields-v2", "version", 2);
    }

    private void seed(String bucket, String id, Object... fields) {
        Map<String, Object> row = new LinkedHashMap<>();
        for (int i = 0; i < fields.length; i += 2) row.put(fields[i].toString(), fields[i + 1]);
        put(bucket, id, row);
    }

    List<Map<String, Object>> list(String bucket) {
        return db.query("SELECT payload FROM work_record WHERE bucket=? ORDER BY updated_at DESC,id", (rs, i) -> decode(rs.getString(1)), bucket);
    }

    List<Map<String, Object>> examRows(String examId) {
        return db.query("""
            SELECT payload FROM work_record
            WHERE bucket='grades' AND payload->>'$.examId'=? AND JSON_CONTAINS_PATH(payload, 'one', '$.remedialId')=0
            ORDER BY updated_at DESC,id
            """, (rs, i) -> decode(rs.getString(1)), examId);
    }

    Optional<Map<String, Object>> find(String bucket, String id) {
        return db.query("SELECT payload FROM work_record WHERE bucket=? AND id=?", (rs, i) -> decode(rs.getString(1)), bucket, id).stream().findFirst();
    }

    Optional<Map<String, Object>> findForUpdate(String bucket, String id) {
        return db.query("SELECT payload FROM work_record WHERE bucket=? AND id=? FOR UPDATE",
            (rs, i) -> decode(rs.getString(1)), bucket, id).stream().findFirst();
    }

    boolean gradeHasCorrections(String id) {
        return Boolean.TRUE.equals(db.queryForObject("""
            SELECT EXISTS(SELECT 1 FROM work_record WHERE bucket='corrections' AND payload->>'$.gradeId'=?)
            """, Boolean.class, id));
    }

    boolean gradeHasRemedials(String id) {
        return Boolean.TRUE.equals(db.queryForObject("""
            SELECT EXISTS(SELECT 1 FROM work_record WHERE bucket='remedial' AND payload->>'$.originalGradeId'=?)
            """, Boolean.class, id));
    }

    Map<String, Object> require(String bucket, String id) {
        return find(bucket, id).orElseThrow(() -> problem(404, "找不到对应记录"));
    }

    List<Map<String, Object>> studentRows(String bucket, String id, String term) {
        return db.query("""
            SELECT payload FROM work_record
            WHERE bucket = ? AND payload->>'$.studentId' = ?
              AND (? = '' OR payload->>'$.term' = ?)
            ORDER BY updated_at DESC, id
            """, (rs, i) -> decode(rs.getString(1)), bucket, id, term, term);
    }

    List<Map<String, Object>> applicantRows(String bucket, String applicantId) {
        return db.query("""
            SELECT payload FROM work_record
            WHERE bucket=? AND payload->>'$.applicantId'=?
            ORDER BY updated_at DESC,id
            """, (rs, i) -> decode(rs.getString(1)), bucket, applicantId);
    }

    List<Map<String, Object>> findStudents(String name, String studentNo) {
        return db.query("""
            SELECT payload FROM work_record
            WHERE bucket = 'students'
              AND (? = '' OR payload->>'$.name' = ?)
              AND (? = '' OR payload->>'$.studentNo' = ?)
            ORDER BY id
            """, (rs, i) -> decode(rs.getString(1)), name, name, studentNo, studentNo);
    }

    Map<String, Object> put(String bucket, String id, Map<String, Object> values) {
        Map<String, Object> row = new LinkedHashMap<>(values);
        row.put("id", id);
        db.update("INSERT INTO work_record (bucket,id,payload) VALUES(?,?,?) ON DUPLICATE KEY UPDATE payload=VALUES(payload), updated_at=CURRENT_TIMESTAMP(6)", bucket, id, encode(row));
        return row;
    }

    boolean delete(String bucket, String id) {
        return db.update("DELETE FROM work_record WHERE bucket=? AND id=?", bucket, id) > 0;
    }

    @Transactional
    public void insertAll(String bucket, List<Map<String, Object>> rows) {
        for (var row : rows) put(bucket, UUID.randomUUID().toString(), row);
    }

    @Transactional
    public Map<String, Object> completeRemedial(String id, Map<String, Object> record, Map<String, Object> grade) {
        String gradeId = UUID.randomUUID().toString();
        Map<String, Object> linkedGrade = new LinkedHashMap<>(grade);
        linkedGrade.put("remedialId", id);
        put("grades", gradeId, linkedGrade);
        record.put("resultGradeId", gradeId);
        return put("remedial", id, record);
    }

    void lockTimetable() {
        // 排课、课表导入与换课审批共用这一行锁，冲突校验和保存必须串行。
        db.update("""
            INSERT INTO work_record (bucket,id,payload) VALUES ('system','timetable-write','{}')
            ON DUPLICATE KEY UPDATE id=id
            """);
    }

    Map<String, Object> decode(String body) {
        try {
            return json.readValue(body, new TypeReference<>() {});
        } catch (Exception ex) {
            throw new IllegalStateException("无法读取记录", ex);
        }
    }

    String encode(Object value) {
        try {
            return json.writeValueAsString(value);
        } catch (Exception ex) {
            throw new IllegalStateException("无法保存记录", ex);
        }
    }
}
