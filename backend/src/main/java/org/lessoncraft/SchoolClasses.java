package org.lessoncraft;

import jakarta.annotation.PostConstruct;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@Service
class SchoolClasses {
    private static final int GRADE_LIMIT = 64;
    private static final int NAME_LIMIT = 160;
    private final JdbcTemplate db;
    private final RecordStore store;
    private final TransactionTemplate transactions;

    SchoolClasses(JdbcTemplate db, RecordStore store, TransactionTemplate transactions) {
        this.db = db;
        this.store = store;
        this.transactions = transactions;
    }

    @PostConstruct
    void initialize() {
        db.execute("""
            CREATE TABLE IF NOT EXISTS school_class (
                id CHAR(36) PRIMARY KEY,
                grade VARCHAR(64) NOT NULL,
                class_name VARCHAR(160) NOT NULL UNIQUE
            ) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin
            """);
        transactions.executeWithoutResult(status -> migrateStudents());
    }

    private void migrateStudents() {
        // 用已存在的系统记录串行化迁移，两个实例启动时只迁移一次。
        db.queryForObject("SELECT id FROM work_record WHERE bucket='system' AND id='seed' FOR UPDATE", String.class);
        if (store.find("system", "class-directory-v1").isPresent()) return;

        Map<String, SchoolClass> classes = new LinkedHashMap<>();
        List<Object[]> links = new ArrayList<>();
        for (var student : store.list("students")) {
            String id = text(student, "id");
            String grade = text(student, "grade");
            String name = text(student, "className");
            if (!validField(grade, GRADE_LIMIT) || !validField(name, NAME_LIMIT)) {
                throw new IllegalStateException("学生 " + id + " 的年级或班级名称无法迁移，请核对档案");
            }
            SchoolClass schoolClass = classes.computeIfAbsent(name, key -> newClass(grade, key));
            if (!schoolClass.grade().equals(grade)) {
                throw new IllegalStateException("学生 " + id + " 的班级「" + name + "」同时用于不同年级，请核对档案");
            }
            links.add(new Object[]{schoolClass.id(), id});
        }
        classes.values().forEach(this::insert);
        db.batchUpdate("""
            UPDATE work_record SET payload=JSON_SET(payload, '$.classId', ?)
            WHERE bucket='students' AND id=?
            """, links);
        store.put("system", "class-directory-v1", Map.of("version", 1));
    }

    List<SchoolClass> list(ClassScope scope) {
        return list().stream().filter(row -> scope.allowsClass(row.className())).toList();
    }

    SchoolClass create(Map<String, Object> body) {
        String grade = text(body, "grade").strip();
        String name = text(body, "className").strip();
        if (!validField(grade, GRADE_LIMIT) || !validField(name, NAME_LIMIT))
            throw problem(400, "请填写有效的年级和班级名称");
        if (name.matches("(?s).*[，,、\\r\\n].*"))
            throw problem(400, "班级名称不能包含负责班级使用的分隔符");
        SchoolClass schoolClass = newClass(grade, name);
        try {
            insert(schoolClass);
        } catch (DuplicateKeyException ex) {
            throw problem(409, "该班级名称已存在");
        }
        return schoolClass;
    }

    Map<String, SchoolClass> byName() {
        Map<String, SchoolClass> result = new LinkedHashMap<>();
        for (var row : list()) result.put(row.className(), row);
        return result;
    }

    void assign(Map<String, Object> student, Map<String, SchoolClass> classes) {
        SchoolClass schoolClass = classes.get(text(student, "className"));
        if (schoolClass == null) throw problem(400, "班级字典中没有该班级，请先由管理员创建");
        if (!schoolClass.grade().equals(student.get("grade"))) throw problem(400, "所填年级与班级字典不一致");
        student.put("classId", schoolClass.id());
    }

    private List<SchoolClass> list() {
        return db.query("SELECT id,grade,class_name FROM school_class ORDER BY grade,class_name",
            (rs, index) -> new SchoolClass(rs.getString("id"), rs.getString("grade"), rs.getString("class_name")));
    }

    private void insert(SchoolClass schoolClass) {
        db.update("INSERT INTO school_class (id,grade,class_name) VALUES (?,?,?)",
            schoolClass.id(), schoolClass.grade(), schoolClass.className());
    }

    private static SchoolClass newClass(String grade, String name) {
        return new SchoolClass(UUID.randomUUID().toString(), grade, name);
    }

    private static boolean validField(String value, int limit) {
        return !value.isBlank() && value.codePointCount(0, value.length()) <= limit;
    }

    record SchoolClass(String id, String grade, String className) { }
}
