package org.lessoncraft;

import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.time.format.DateTimeParseException;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import java.util.function.Supplier;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@Service
class SchoolRemedials {
    private static final Set<String> ACTIVE = Set.of("待处理", "进行中");
    private final RecordStore store;
    private final SchoolExams exams;
    private final TransactionTemplate transactions;

    SchoolRemedials(RecordStore store, SchoolExams exams, TransactionTemplate transactions) {
        this.store = store;
        this.exams = exams;
        this.transactions = transactions;
    }

    Map<String, Object> save(ClassScope scope, String id, Map<String, Object> body, boolean update) {
        if (!update) return register(scope, id, body);
        var before = scope.require("remedial", id);
        scope.checkWrite("remedial", before);
        return lockRecord(before, () -> {
            var old = requireLocked(id);
            scope.checkWrite("remedial", old);
            String originalId = text(old, "originalGradeId");
            String supplied = text(body, "originalGradeId").strip();
            if (!supplied.isEmpty() && !supplied.equals(originalId))
                throw problem(409, "登记后不可替换原成绩，请取消后重新登记");
            String status = required(body, "status");
            String type = type(body);
            if (!transition(text(old, "status"), status)) throw problem(409, "请按登记、排期、录入结果的顺序处理");
            Map<String, Object> row = new LinkedHashMap<>(old);
            if (originalId.isEmpty()) {
                updateLegacy(scope, row, body, old, type);
            } else if (!type.equals(old.get("type"))) {
                throw problem(409, "登记后不可更换补考或重修类型");
            }
            row.put("status", status);
            row.put("detail", required(body, "detail"));
            setSchedule(row, body, status);
            return "已完成".equals(status) ? complete(id, row, body) : store.put("remedial", id, row);
        });
    }

    void delete(ClassScope scope, String id) {
        var before = scope.require("remedial", id);
        scope.checkWrite("remedial", before);
        lockRecord(before, () -> {
            var row = requireLocked(id);
            scope.checkWrite("remedial", row);
            if (!"待处理".equals(row.get("status"))) throw problem(409, "已排期的记录请使用取消流程");
            return store.delete("remedial", id);
        });
    }

    private Map<String, Object> register(ClassScope scope, String id, Map<String, Object> body) {
        if (!"待处理".equals(body.get("status"))) throw problem(409, "请先登记补考或重修");
        String originalId = required(body, "originalGradeId");
        String type = type(body);
        var source = scope.require("grades", originalId);
        String examId = text(source, "examId");
        if (examId.isEmpty() || source.containsKey("remedialId")) throw problem(400, "请选择已关联考试的原考成绩或缺考记录");
        return exams.withExamLock(examId, () -> {
            var grade = store.findForUpdate("grades", originalId).orElseThrow(() -> problem(409, "原考成绩已被移除"));
            String subjectId = text(grade, "examSubjectId");
            if (!examId.equals(grade.get("examId")) || subjectId.isEmpty() || !(grade.get("maxScore") instanceof Number))
                throw problem(409, "原考成绩关联已变化，请刷新后重试");
            Map<String, Object> row = new LinkedHashMap<>();
            for (String key : Set.of("studentId", "subject", "term", "exam", "examId", "examSubjectId", "maxScore"))
                row.put(key, grade.get(key));
            scope.checkWrite("remedial", row);
            // 同一次登记只保留一条办理中的记录，历史完成或取消可以另行登记。
            boolean active = store.studentRows("remedial", text(row, "studentId"), text(row, "term")).stream()
                .anyMatch(item -> originalId.equals(item.get("originalGradeId")) && type.equals(item.get("type"))
                    && ACTIVE.contains(text(item, "status")));
            if (active) throw problem(409, "该原考科目已有同类型记录在办理");
            row.put("originalGradeId", originalId);
            row.put("originalScore", grade.get("score"));
            row.put("originalAbsent", Boolean.TRUE.equals(grade.get("absent")));
            row.put("type", type);
            row.put("status", "待处理");
            row.put("detail", required(body, "detail"));
            return store.put("remedial", id, row);
        });
    }

    private Map<String, Object> complete(String id, Map<String, Object> row, Map<String, Object> body) {
        boolean linked = row.get("maxScore") instanceof Number && row.containsKey("originalGradeId");
        Map<String, Object> grade = new LinkedHashMap<>();
        for (String key : Set.of("studentId", "subject", "term")) grade.put(key, row.get(key));
        grade.put("exam", text(row, "exam") + "（" + row.get("type") + "）");
        String input = text(body, "score").strip();
        if (linked) {
            row.put("score", SchoolExams.score(input, new BigDecimal(row.get("maxScore").toString())));
            grade.put("maxScore", row.get("maxScore"));
            grade.put("originalGradeId", row.get("originalGradeId"));
        } else {
            if (!input.matches("[0-9]{1,3}") || Integer.parseInt(input) > 100)
                throw problem(400, "历史补考或重修成绩须为 0 到 100 的整数");
            boolean duplicate = store.studentRows("grades", text(grade, "studentId"), text(grade, "term")).stream()
                .anyMatch(item -> grade.get("exam").equals(item.get("exam")) && grade.get("subject").equals(item.get("subject")));
            if (duplicate) throw problem(409, "该历史成绩已存在");
            int score = Integer.parseInt(input);
            row.put("score", score);
            row.put("outcome", legacyOutcome(score));
        }
        grade.put("score", row.get("score"));
        return store.completeRemedial(id, row, grade);
    }

    private static void setSchedule(Map<String, Object> row, Map<String, Object> body, String status) {
        String scheduledOn = text(body, "scheduledOn").strip();
        if (!scheduledOn.isEmpty()) {
            try {
                row.put("scheduledOn", LocalDate.parse(scheduledOn).toString());
            } catch (DateTimeParseException error) {
                throw problem(400, "请输入有效考试日期");
            }
        }
        String arrangement = text(body, "arrangement").strip();
        if (arrangement.length() > 3000) throw problem(400, "修读安排最多 3000 字");
        if (!arrangement.isEmpty()) row.put("arrangement", arrangement);
        if (Set.of("进行中", "已完成").contains(status)) {
            if (text(row, "scheduledOn").isEmpty()) throw problem(400, "请填写考试日期");
            if ("重修".equals(row.get("type")) && row.containsKey("originalGradeId") && text(row, "arrangement").isEmpty())
                throw problem(400, "请填写重修的修读安排");
        }
    }

    private static void updateLegacy(ClassScope scope, Map<String, Object> row, Map<String, Object> body,
                                     Map<String, Object> old, String type) {
        row.put("type", type);
        for (String key : Set.of("studentId", "subject", "term", "exam")) row.put(key, required(body, key));
        if (!"待处理".equals(old.get("status")) && Set.of("studentId", "subject", "type", "term", "exam").stream()
            .anyMatch(key -> !row.get(key).equals(old.get(key))))
            throw problem(409, "排期后不能修改学生、科目和考试信息");
        scope.require("students", text(row, "studentId"));
        scope.checkWrite("remedial", row);
    }

    private <T> T lockRecord(Map<String, Object> row, Supplier<T> operation) {
        String examId = text(row, "examId");
        return examId.isEmpty() ? transactions.execute(status -> operation.get()) : exams.withExamLock(examId, operation);
    }

    private Map<String, Object> requireLocked(String id) {
        return store.findForUpdate("remedial", id).orElseThrow(() -> problem(404, "找不到补考或重修记录"));
    }

    private static boolean transition(String before, String after) {
        return switch (before) {
            case "待处理" -> Set.of("待处理", "进行中", "已取消").contains(after);
            case "进行中" -> Set.of("进行中", "已完成", "已取消").contains(after);
            default -> false;
        };
    }

    private static String type(Map<String, Object> body) {
        String type = text(body, "type");
        if (!Set.of("补考", "重修").contains(type)) throw problem(400, "请选择补考或重修");
        return type;
    }

    private static String required(Map<String, Object> body, String key) {
        String value = text(body, key).strip();
        if (value.isBlank() || value.length() > 3000) {
            if ("originalGradeId".equals(key)) throw problem(400, "请选择原考成绩或缺考记录");
            throw problem(400, "请填写有效的必填字段");
        }
        return value;
    }

    static String legacyOutcome(int score) { return score >= 60 ? "通过" : "未通过"; }
}
