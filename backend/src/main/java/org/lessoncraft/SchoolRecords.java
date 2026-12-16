package org.lessoncraft;

import org.springframework.stereotype.Service;
import org.lessoncraft.SchoolPreviewCard.Row;
import org.lessoncraft.SchoolPreviewCard.Change;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.time.LocalDate;
import java.time.format.DateTimeParseException;
import java.util.*;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@Service
class SchoolRecords {
    static final Set<String> APPROVALS = Set.of("swaps", "corrections");
    static final Set<String> IMPORTABLE = Set.of("students", "grades", "timetable", "fitness");
    private static final Map<String, List<String>> REQUIRED = Map.ofEntries(
        Map.entry("students", List.of("studentNo", "name", "grade", "className", "gender", "status")),
        Map.entry("grades", List.of("studentId")),
        Map.entry("timetable", List.of()),
        Map.entry("fitness", List.of("studentId", "type")),
        Map.entry("awards", List.of("studentId", "type", "detail", "date")),
        Map.entry("behavior", List.of("studentId", "type", "detail", "date")),
        Map.entry("corrections", List.of()),
        Map.entry("swaps", List.of()),
        Map.entry("remedial", List.of())
    );
    private final RecordStore store;
    private final SchoolClasses classes;
    private final SchoolExams exams;
    private final GradeCorrections corrections;
    private final SchoolRemedials remedials;
    private final SchoolTimetable timetable;
    private final SchoolSwaps swaps;
    private final SchoolStudents students;

    SchoolRecords(RecordStore store, SchoolClasses classes, SchoolExams exams, GradeCorrections corrections,
                  SchoolRemedials remedials, SchoolTimetable timetable, SchoolSwaps swaps, SchoolStudents students) {
        this.store = store;
        this.classes = classes;
        this.exams = exams;
        this.corrections = corrections;
        this.remedials = remedials;
        this.timetable = timetable;
        this.swaps = swaps;
        this.students = students;
    }

    List<Map<String, Object>> list(ClassScope scope, String bucket) {
        requireBucket(bucket);
        if ("timetable".equals(bucket)) return scope.filter(bucket, timetable.rows());
        return scope.list(bucket);
    }

    Map<String, Long> home(ClassScope scope) {
        return Map.of(
            "students", scope.list("students").stream().filter(row -> "在读".equals(row.get("status"))).count(),
            "grades", (long) scope.list("grades").size(),
            "timetable", scope.list("timetable").stream().filter(row -> !row.containsKey("sourceSlotId")).count(),
            "swaps", scope.list("swaps").stream().filter(row -> "待审核".equals(row.get("status"))).count()
        );
    }

    synchronized Map<String, Object> transferStudent(ClassScope scope, String id, Map<String, Object> body) {
        return students.transfer(scope, id, body);
    }

    synchronized Map<String, Object> save(ClassScope scope, String bucket, String id, Map<String, Object> body, boolean update) {
        requireBucket(bucket);
        scope.requireWriteAccess(bucket);
        if (update && APPROVALS.contains(bucket)) throw problem(409, "申请提交后请通过审核操作处理");
        if ("corrections".equals(bucket)) return corrections.submit(scope, id, body);
        if ("remedial".equals(bucket)) return remedials.save(scope, id, body, update);
        if ("swaps".equals(bucket)) return swaps.submit(scope, id, body);
        if ("timetable".equals(bucket)) return timetable.save(scope, id, body, update);
        Map<String, Object> old = update ? scope.require(bucket, id) : Map.of();
        if (update) scope.checkWrite(bucket, old);
        if ("students".equals(bucket)) {
            SchoolStudents.requireEditable(old);
            var row = validatedStudent(scope, id, body);
            return update ? students.update(scope, id, old, row) : store.put(bucket, id, row);
        }
        if (old.containsKey("remedialId")) throw problem(409, "补考或重修成绩请通过成绩更正流程处理");
        Map<String, Object> row = validate(scope, bucket, body, old, "grades".equals(bucket) ? exams.list() : List.of());
        if ("grades".equals(bucket)) {
            return exams.writeDrafts(List.of(text(row, "examId")), () -> {
                if (update) unchangedGrade(id, old);
                row.put("revision", GradeCorrections.revision(old) + 1);
                checkUnique(bucket, row, store.list(bucket), Set.of(id));
                return store.put(bucket, id, row);
            });
        }
        checkUnique(bucket, row, store.list(bucket), Set.of(id));
        return store.put(bucket, id, row);
    }

    Map<String, Object> previewStudentEdit(ClassScope scope, Map<String, Object> student, Map<String, String> changes) {
        scope.checkWrite("students", student);
        SchoolStudents.requireEditable(student);
        return studentEditRow(scope, student, changes);
    }

    SchoolSubmission previewStudentCreate(ClassScope scope, Map<String, Object> body) {
        scope.requireWriteAccess("students");
        var row = validatedStudent(scope, "", body);
        return SchoolSubmission.prepare("students", "student_create", "新增学生预览", row, List.of(
            new Row("学生", text(row, "name")), new Row("学号", text(row, "studentNo")),
            new Row("年级", text(row, "grade")), new Row("班级", text(row, "className")),
            new Row("性别", text(row, "gender")), new Row("学籍状态", text(row, "status"))), List.of());
    }

    SchoolSubmission previewCorrection(ClassScope scope, Map<String, Object> student, Map<String, Object> grade,
                                       String score, String detail) {
        var body = new LinkedHashMap<String, Object>(Map.of("gradeId", text(grade, "id"), "score", score, "detail", detail));
        var request = corrections.preview(scope, body);
        body.put("expectedRevision", text(request, "originalRevision"));
        String original = Boolean.TRUE.equals(request.get("originalAbsent")) ? "缺考" : text(request, "originalScore");
        return SchoolSubmission.prepare("corrections", "grade_correction", "成绩更正申请", body, List.of(
            new Row("学生", text(student, "name")), new Row("学号", text(student, "studentNo")),
            new Row("班级", text(student, "className")), new Row("考试", text(grade, "term") + " " + text(grade, "exam")),
            new Row("科目", text(grade, "subject")), new Row("原因", detail)),
            List.of(new Change("成绩", original, text(request, "score"))));
    }

    SchoolSubmission previewSwap(ClassScope scope, String term, String className, int week,
                                 int fromDay, int fromPeriod, int toDay, int toPeriod, String detail) {
        scope.requireWriteAccess("swaps");
        if (!scope.allowsClass(className)) throw problem(403, "该班级不在当前账号的权限范围内");
        var rows = timetable.rows().stream().filter(row -> text(row, "className").equals(className))
            .filter(row -> SchoolChatAgent.normalizeTerm(text(row, "term")).equals(term))
            .filter(row -> SchoolTimetable.inWeek(row, week)).toList();
        var first = matchingLesson(rows, fromDay, fromPeriod);
        var next = matchingLesson(rows, toDay, toPeriod);
        var body = new LinkedHashMap<String, Object>(Map.of("slotId", text(first, "id"), "targetId", text(next, "id"),
            "week", week, "detail", detail));
        body.put("expectedSlots", SchoolSwaps.expectedSlots(swaps.preview(scope, body)));
        String from = text(first, "subject") + " · " + text(first, "teacher");
        String to = text(next, "subject") + " · " + text(next, "teacher");
        return SchoolSubmission.prepare("swaps", "schedule_swap", "换课申请", body, List.of(
            new Row("班级", className), new Row("学期", text(first, "term")),
            new Row("教学周", "第 " + week + " 周"), new Row("原因", detail)), List.of(
            new Change("周" + "一二三四五六日".charAt(fromDay - 1) + " 第" + fromPeriod + "节", from, to),
            new Change("周" + "一二三四五六日".charAt(toDay - 1) + " 第" + toPeriod + "节", to, from)));
    }

    private static Map<String, Object> matchingLesson(List<Map<String, Object>> rows, int day, int period) {
        var matches = rows.stream().filter(row -> Integer.toString(day).equals(text(row, "day"))
            && Integer.toString(period).equals(text(row, "period"))).toList();
        if (matches.size() != 1) throw problem(422, "本周没有唯一匹配的课次，请核对学期、班级和节次");
        return matches.get(0);
    }

    synchronized void confirmStudentEdit(ClassScope scope, StudentEditDraft draft) {
        var student = store.findForUpdate("students", draft.studentId())
            .orElseThrow(() -> problem(409, "该学生档案已被移除，请重新发起修改"));
        scope.checkWrite("students", student);
        SchoolStudents.requireEditable(student);
        if (!studentSnapshot(student).equals(draft.before()))
            throw problem(409, "学生档案已变化，请重新发起修改以核对最新信息");
        var row = studentEditRow(scope, student, draft.changes());
        students.update(scope, draft.studentId(), student, row);
    }

    static Map<String, String> studentSnapshot(Map<String, Object> student) {
        Map<String, String> fields = new LinkedHashMap<>();
        for (String key : REQUIRED.get("students")) fields.put(key, text(student, key));
        return fields;
    }

    private Map<String, Object> studentEditRow(ClassScope scope, Map<String, Object> student, Map<String, String> changes) {
        var body = new LinkedHashMap<>(student);
        body.putAll(changes);
        return validatedStudent(scope, text(student, "id"), body);
    }

    private Map<String, Object> validatedStudent(ClassScope scope, String id, Map<String, Object> body) {
        var row = validate(scope, "students", body, Map.of(), List.of());
        classes.assign(row, classes.byName());
        checkUnique("students", row, store.list("students"), Set.of(id));
        return row;
    }

    Batch preview(ClassScope scope, String bucket, List<Map<String, Object>> inputs) {
        requireImportable(bucket);
        scope.requireWriteAccess(bucket);
        if (inputs.isEmpty() || inputs.size() > 500) throw problem(400, "请导入 1 至 500 条记录");
        boolean timetableImport = "timetable".equals(bucket);
        List<Map<String, Object>> existing = new ArrayList<>(timetableImport ? timetable.rows() : store.list(bucket));
        boolean studentImport = "students".equals(bucket);
        Map<String, SchoolClasses.SchoolClass> classDirectory = studentImport ? classes.byName() : Map.of();
        List<SchoolExams.Exam> examCatalog = "grades".equals(bucket) ? exams.list() : List.of();
        Map<String, Map<String, Object>> roster = new HashMap<>();
        if (studentImport) {
            for (var student : existing) roster.put(studentNumber(student), student);
        }
        Map<String, String> students = new HashMap<>();
        if (Set.of("grades", "fitness").contains(bucket)) {
            for (var student : scope.list("students")) students.put(text(student, "studentNo").toUpperCase(Locale.ROOT), text(student, "id"));
        }
        List<Map<String, Object>> valid = new ArrayList<>();
        List<Map<String, Object>> errors = new ArrayList<>();
        List<Integer> skipped = new ArrayList<>();
        for (int i = 0; i < inputs.size(); i++) {
            Map<String, Object> input = new LinkedHashMap<>(inputs.get(i));
            int line = input.get("line") instanceof Number number ? number.intValue() : i + 2;
            try {
                if (Set.of("grades", "fitness").contains(bucket)) {
                    String studentId = students.get(text(input, "studentNo").strip().toUpperCase(Locale.ROOT));
                    if (studentId == null) throw problem(400, "学号不存在或不在当前班级范围内");
                    input.put("studentId", studentId);
                }
                Map<String, Object> row = validate(scope, bucket, input, Map.of(), examCatalog);
                if (studentImport) {
                    classes.assign(row, classDirectory);
                    var previous = roster.putIfAbsent(studentNumber(row), row);
                    if (previous != null) {
                        // 重传相同名册只跳过相同资料，不覆盖同学号的不同记录。
                        if (!same(row, previous, "name", "grade", "className", "gender", "status"))
                            throw problem(409, "该学号已出现，但学生资料不一致，请核对这一行");
                        skipped.add(line);
                        continue;
                    }
                } else {
                    if (timetableImport) SchoolTimetable.checkConflict(row, existing, Set.of());
                    else checkUnique(bucket, row, existing, Set.of());
                    existing.add(row);
                }
                valid.add(row);
            } catch (ApiProblem ex) {
                errors.add(Map.of("line", line, "message", ex.getMessage()));
            }
        }
        return new Batch(valid, errors, skipped);
    }

    synchronized Map<String, Integer> commit(ClassScope scope, String bucket, List<Map<String, Object>> inputs) {
        // 提交时重用预览规则，防止预览后数据变化造成越权或重复记录。
        if ("timetable".equals(bucket)) return timetable.write(() -> insertBatch(bucket, checked(preview(scope, bucket, inputs))));
        Batch batch = checked(preview(scope, bucket, inputs));
        if ("grades".equals(bucket)) {
            return exams.writeDrafts(batch.rows().stream().map(row -> text(row, "examId")).toList(),
                () -> insertBatch(bucket, checked(preview(scope, bucket, inputs))));
        }
        return insertBatch(bucket, batch);
    }

    private static Batch checked(Batch batch) {
        if (!batch.errors().isEmpty()) {
            var first = batch.errors().get(0);
            throw problem(409, "第 " + first.get("line") + " 行：" + first.get("message"));
        }
        return batch;
    }

    private Map<String, Integer> insertBatch(String bucket, Batch batch) {
        if (!batch.rows().isEmpty()) store.insertAll(bucket, batch.rows());
        return Map.of("imported", batch.rows().size(), "skipped", batch.skipped().size());
    }

    synchronized void delete(ClassScope scope, String bucket, String id) {
        requireBucket(bucket);
        if ("remedial".equals(bucket)) {
            remedials.delete(scope, id);
            return;
        }
        if ("timetable".equals(bucket)) {
            timetable.delete(scope, id);
            return;
        }
        if ("students".equals(bucket)) {
            students.delete(scope, id);
            return;
        }
        Map<String, Object> row = scope.require(bucket, id);
        scope.checkWrite(bucket, row);
        if (APPROVALS.contains(bucket)) throw problem(409, "申请记录保留审核历史");
        if ("grades".equals(bucket) && row.containsKey("remedialId")) throw problem(409, "该成绩与补考或重修记录关联");
        if ("grades".equals(bucket)) {
            exams.writeDrafts(List.of(text(row, "examId")), () -> {
                unchangedGrade(id, row);
                if (store.gradeHasCorrections(id)) throw problem(409, "该成绩已有更正申请记录");
                if (store.gradeHasRemedials(id)) throw problem(409, "该成绩已有补考或重修记录");
                return store.delete(bucket, id);
            });
        } else {
            store.delete(bucket, id);
        }
    }

    private void unchangedGrade(String id, Map<String, Object> old) {
        var current = store.findForUpdate("grades", id).orElseThrow(() -> problem(409, "原成绩已被移除"));
        if (GradeCorrections.revision(current) != GradeCorrections.revision(old))
            throw problem(409, "原成绩已变化，请刷新后重试");
    }

    synchronized Map<String, Object> review(ClassScope scope, String bucket, String id, String decision) {
        if (!scope.admin()) throw problem(403, "请切换为管理员账号");
        if (!APPROVALS.contains(bucket) || !Set.of("已通过", "已驳回").contains(decision))
            throw problem(400, "请选择有效的审核结论");
        if ("corrections".equals(bucket)) return corrections.review(scope, id, decision);
        return swaps.review(scope, id, decision);
    }

    private Map<String, Object> validate(ClassScope scope, String bucket, Map<String, Object> body,
                                         Map<String, Object> old, List<SchoolExams.Exam> examCatalog) {
        if ("timetable".equals(bucket)) return timetable.validate(scope, body);
        if ("grades".equals(bucket)) {
            String studentId = text(body, "studentId").strip();
            if (studentId.isEmpty()) throw problem(400, "请选择学生");
            return exams.grade(scope, scope.require("students", studentId), body, old, examCatalog);
        }
        Map<String, Object> row = new LinkedHashMap<>();
        for (String key : REQUIRED.get(bucket)) {
            String value = text(body, key).strip();
            if (value.isEmpty() || value.length() > 3000) throw problem(400, "请填写有效的必填字段");
            row.put(key, value);
        }
        if (row.containsKey("studentId")) scope.require("students", text(row, "studentId"));
        switch (bucket) {
            case "students" -> {
                String studentNo = text(row, "studentNo").toUpperCase(Locale.ROOT);
                if (!studentNo.matches("[A-Z0-9_-]{1,32}")) throw problem(400, "学号为 1–32 位字母、数字、下划线或短横线");
                row.put("studentNo", studentNo);
                oneOf(row, "gender", "男", "女", "未填写");
                oneOf(row, "status", "在读", "转出", "毕业");
            }
            case "fitness" -> fitness(row, body);
            case "awards", "behavior" -> observation(scope, bucket, row, body, old);
        }
        scope.checkWrite(bucket, row);
        return row;
    }

    private void observation(ClassScope scope, String bucket, Map<String, Object> row,
                             Map<String, Object> body, Map<String, Object> old) {
        date(row, "date");
        if ("awards".equals(bucket)) {
            oneOf(row, "type", "奖励", "惩罚");
            String level = text(body, "level").strip();
            if (level.length() > 50) throw problem(400, "奖惩级别最多 50 字");
            if (!level.isEmpty()) row.put("level", level);
        } else {
            oneOf(row, "type", "课堂参与", "考勤", "卫生", "其他");
        }
        String now = Instant.now().toString();
        if (old.isEmpty()) {
            row.put("recordedById", scope.actorId());
            row.put("recordedByName", scope.actorName());
            row.put("recordedAt", now);
        } else {
            if (body.containsKey("editedAt") && !text(body, "editedAt").equals(text(old, "editedAt")))
                throw problem(409, "记录已变化，请重新打开后编辑");
            for (String key : List.of("recordedById", "recordedByName", "recordedAt")) {
                if (old.containsKey(key)) row.put(key, old.get(key));
            }
            row.put("editedById", scope.actorId());
            row.put("editedByName", scope.actorName());
            row.put("editedAt", now);
        }
    }

    private void fitness(Map<String, Object> row, Map<String, Object> body) {
        oneOf(row, "type", "学期", "毕业");
        for (String key : List.of("term", "detail", "measuredOn")) {
            String value = text(body, key).strip();
            if (value.length() > 3000) throw problem(400, "体测字段过长，请核对");
            if (!value.isEmpty()) row.put(key, value);
        }
        if ("学期".equals(row.get("type")) && !row.containsKey("term")) throw problem(400, "请填写测试学期");
        if (row.containsKey("measuredOn")) date(row, "measuredOn");
        if ("毕业".equals(row.get("type"))) row.put("graduationYear", integer(body, "graduationYear", 2000, 2100));
        String status = text(body, "measurementStatus").strip();
        row.put("measurementStatus", status.isEmpty() ? "已测" : status);
        oneOf(row, "measurementStatus", "已测", "缺测");
        row.put("ruleVersion", "manual-demo-v1");
        if ("缺测".equals(row.get("measurementStatus"))) {
            if (!text(body, "score").isBlank()) throw problem(400, "缺测记录的总分应留空");
            row.put("score", null);
            row.put("level", "缺测");
        } else {
            if (text(body, "score").isBlank()) throw problem(400, "已测记录请填写总分");
            optionalDecimal(row, body, "score", 0, 100);
            row.put("level", fitnessLevel(((BigDecimal) row.get("score")).doubleValue()));
        }
        optionalDecimal(row, body, "height", 50, 250);
        optionalDecimal(row, body, "weight", 10, 250);
        if (!text(body, "vitalCapacity").isBlank()) row.put("vitalCapacity", integer(body, "vitalCapacity", 100, 15000));
        if (row.containsKey("height") && row.containsKey("weight")) {
            BigDecimal meters = ((BigDecimal) row.get("height")).movePointLeft(2);
            row.put("bmi", ((BigDecimal) row.get("weight")).divide(meters.pow(2), 1, RoundingMode.HALF_UP));
        }
    }

    static String fitnessLevel(double score) {
        return score >= 90 ? "优秀" : score >= 80 ? "良好" : score >= 60 ? "合格" : "未达标";
    }

    private void checkUnique(String bucket, Map<String, Object> row, List<Map<String, Object>> existing, Set<String> ignored) {
        for (Map<String, Object> other : existing) {
            if (ignored.contains(text(other, "id"))) continue;
            boolean duplicate = switch (bucket) {
                case "students" -> studentNumber(row).equals(studentNumber(other));
                case "grades" -> !other.containsKey("remedialId") && (row.containsKey("examSubjectId") && other.containsKey("examSubjectId")
                    ? same(row, other, "studentId", "examSubjectId")
                    : same(row, other, "studentId", "term", "exam", "subject"));
                case "fitness" -> same(row, other, "studentId", "type")
                    && ("毕业".equals(row.get("type")) ? same(row, other, "graduationYear") : same(row, other, "term"));
                default -> false;
            };
            if (duplicate) throw problem(409, "该记录已存在");
        }
    }

    private static boolean same(Map<String, Object> first, Map<String, Object> second, String... keys) {
        return Arrays.stream(keys).allMatch(key -> text(first, key).equals(text(second, key)));
    }

    private static String studentNumber(Map<String, Object> row) {
        return text(row, "studentNo").strip().toUpperCase(Locale.ROOT);
    }

    private void optionalDecimal(Map<String, Object> row, Map<String, Object> body, String key, int min, int max) {
        if (text(body, key).isBlank()) return;
        try {
            BigDecimal value = new BigDecimal(text(body, key));
            if (value.scale() <= 2 && value.compareTo(BigDecimal.valueOf(min)) >= 0 && value.compareTo(BigDecimal.valueOf(max)) <= 0) {
                row.put(key, value);
                return;
            }
        } catch (NumberFormatException ignored) { }
        throw problem(400, "体测指标格式或范围无效");
    }

    private String date(Map<String, Object> row, String key) {
        try {
            return LocalDate.parse(text(row, key)).toString();
        } catch (DateTimeParseException ex) {
            throw problem(400, "请输入有效日期");
        }
    }

    private void oneOf(Map<String, Object> row, String key, String... options) {
        if (!Set.of(options).contains(text(row, key))) throw problem(400, "无效的选项：" + text(row, key));
    }

    private int integer(Map<String, Object> row, String key, int min, int max) {
        try {
            int v = Integer.parseInt(text(row, key));
            if (v >= min && v <= max) return v;
        } catch (NumberFormatException ignored) { }
        throw problem(400, "数值必须是 " + min + " 到 " + max + " 之间的整数");
    }

    private void requireBucket(String bucket) {
        if (!REQUIRED.containsKey(bucket)) throw problem(404, "模块不存在");
    }

    static void requireImportable(String bucket) {
        if (!IMPORTABLE.contains(bucket)) throw problem(404, "该模块不支持批量导入");
    }

    record Batch(List<Map<String, Object>> rows, List<Map<String, Object>> errors, List<Integer> skipped) { }
}
