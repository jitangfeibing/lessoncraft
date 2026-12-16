package org.lessoncraft;

import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@Service
class SchoolStudents {
    private static final String HISTORY = "student-transfers";
    private static final List<String> ASSOCIATED = List.of("grades", "fitness", "awards", "behavior", "remedial", HISTORY);
    private final RecordStore store;
    private final SchoolClasses classes;
    private final TransactionTemplate transactions;

    SchoolStudents(RecordStore store, SchoolClasses classes, TransactionTemplate transactions) {
        this.store = store;
        this.classes = classes;
        this.transactions = transactions;
    }

    Detail detail(ClassScope scope, String id) {
        return transactions.execute(status -> {
            var student = scope.require("students", id);
            return new Detail(student, scope.studentRows("grades", id, ""), scope.studentRows("fitness", id, ""),
                scope.studentRows("awards", id, ""), scope.studentRows("behavior", id, ""), scope.studentRows(HISTORY, id, ""));
        });
    }

    Map<String, Object> update(ClassScope scope, String id, Map<String, Object> old, Map<String, Object> row) {
        return transactions.execute(status -> {
            var current = writableStudent(scope, id);
            if (!current.equals(old)) throw problem(409, "学生档案已变化，请刷新后重试");
            if (!text(current, "classId").equals(row.get("classId"))) {
                requireAdmin(scope);
                recordTransfer(scope, id, current, row, "档案班级更正");
            }
            return store.put("students", id, row);
        });
    }

    Map<String, Object> transfer(ClassScope scope, String id, Map<String, Object> body) {
        requireAdmin(scope);
        String source = text(body, "fromClassId").strip();
        String destination = text(body, "toClassId").strip();
        String reason = text(body, "reason").strip();
        if (source.isEmpty() || destination.isEmpty() || reason.isEmpty() || reason.length() > 3000)
            throw problem(400, "请选择原班级和目标班级，并填写转班原因");
        return transactions.execute(status -> {
            var current = writableStudent(scope, id);
            if (!"在读".equals(current.get("status"))) throw problem(409, "仅在读学生可以办理转班");
            if (!source.equals(current.get("classId"))) throw problem(409, "学生当前班级已变化，请刷新档案后重试");
            if (destination.equals(source)) throw problem(400, "请选择不同的目标班级");
            var target = classes.list(scope).stream().filter(row -> destination.equals(row.id())).findFirst()
                .orElseThrow(() -> problem(400, "请选择班级字典中的目标班级"));
            if (!target.grade().equals(current.get("grade"))) throw problem(400, "转班请选择同年级的班级");
            Map<String, Object> moved = new LinkedHashMap<>(current);
            moved.put("classId", target.id());
            moved.put("className", target.className());
            recordTransfer(scope, id, current, moved, reason);
            return store.put("students", id, moved);
        });
    }

    void delete(ClassScope scope, String id) {
        transactions.executeWithoutResult(status -> {
            writableStudent(scope, id);
            if (ASSOCIATED.stream().anyMatch(bucket -> !store.studentRows(bucket, id, "").isEmpty()))
                throw problem(409, "该学生仍有关联记录");
            store.delete("students", id);
        });
    }

    private Map<String, Object> writableStudent(ClassScope scope, String id) {
        var row = store.findForUpdate("students", id).orElseThrow(() -> problem(404, "找不到对应记录"));
        scope.checkWrite("students", row);
        requireEditable(row);
        return row;
    }

    static void requireEditable(Map<String, Object> row) {
        if ("六年级".equals(row.get("grade"))) throw problem(409, "六年级档案已归档，仅供查阅");
    }

    private static void requireAdmin(ClassScope scope) {
        if (!scope.admin()) throw problem(403, "转班由管理员办理");
    }

    private void recordTransfer(ClassScope scope, String id, Map<String, Object> before, Map<String, Object> after, String reason) {
        store.put(HISTORY, UUID.randomUUID().toString(), Map.of(
            "studentId", id, "fromClassId", text(before, "classId"), "fromClassName", text(before, "className"),
            "toClassId", text(after, "classId"), "toClassName", text(after, "className"), "reason", reason,
            "operatorId", scope.actorId(), "operatorName", scope.actorName(), "transferredAt", Instant.now().toString()
        ));
    }

    record Detail(Map<String, Object> student, List<Map<String, Object>> grades, List<Map<String, Object>> fitness,
                  List<Map<String, Object>> awards, List<Map<String, Object>> behavior, List<Map<String, Object>> transfers) { }
}
