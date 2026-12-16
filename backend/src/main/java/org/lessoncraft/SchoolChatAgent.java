package org.lessoncraft;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.time.Year;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Function;
import java.util.function.Supplier;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@Component
class SchoolChatAgent {
    private static final Logger LOG = LoggerFactory.getLogger(SchoolChatAgent.class);
    private static final String RANK_TOOL = "query_exam_rankings";
    private static final String UPDATE_TOOL = "prepare_student_update";
    private static final String FITNESS_TOOL = "query_fitness_records";
    private static final String REQUEST_TOOL = "list_my_requests";
    private static final String CREATE_TOOL = "prepare_student_create";
    private static final String CORRECTION_TOOL = "prepare_grade_correction";
    private static final String SWAP_TOOL = "prepare_schedule_swap";
    private static final Set<String> FITNESS_FIELDS = Set.of("fitnessType", "graduationYear");
    private static final Set<String> REQUEST_FIELDS = Set.of("requestType", "requestStatus", "requestOwner");
    private static final Set<String> SUBMISSION_FIELDS = Set.of("newGender", "newStatus", "newScore", "reason",
        "fromDay", "fromPeriod", "toDay", "toPeriod");
    private static final List<String> FIELDS = Stream.concat(
        Stream.of("studentName", "studentNo", "className", "term", "exam", "subject", "grade", "rankScope",
            "teacherName", "week", "days", "fitnessType", "graduationYear", "requestType", "requestStatus", "requestOwner"),
        Stream.concat(StudentEditDraft.ARGUMENTS.stream(), SUBMISSION_FIELDS.stream())).distinct().toList();
    private static final Set<String> IDENTITY = Set.of("studentId", "studentName", "studentNo", "className");
    private final RecordStore store;
    private final SchoolQuestion legacy;
    private final SchoolClasses classes;
    private final SchoolExams exams;
    private final ExamResults examResults;
    private final SchoolRecords records;
    private final SchoolReadQueries readQueries;
    private final Map<UUID, ToolTurn> activeTurns = new ConcurrentHashMap<>();

    SchoolChatAgent(RecordStore store, SchoolQuestion legacy,
                    SchoolClasses classes, SchoolExams exams, ExamResults examResults, SchoolRecords records,
                    SchoolReadQueries readQueries) {
        this.store = store;
        this.legacy = legacy;
        this.classes = classes;
        this.exams = exams;
        this.examResults = examResults;
        this.records = records;
        this.readQueries = readQueries;
    }

    ToolTurn open(String prompt, Object savedContext, String lastTeachingQuestion, Supplier<ClassScope> currentScope) {
        Map<String, String> previous = readableContext(savedContext, currentScope.get());
        var turn = new ToolTurn(prompt, previous, lastTeachingQuestion, currentScope);
        activeTurns.put(turn.ticket, turn);
        return turn;
    }

    Map<String, String> executeTool(UUID ticket, String tool, Map<String, Object> arguments) {
        ToolTurn turn = ticket == null ? null : activeTurns.get(ticket);
        if (turn == null) throw problem(403, "教务工具回合已结束或不存在");
        return turn.execute(tool, arguments);
    }

    private Turn execute(String tool, Object arguments, String prompt, Map<String, String> previous, ClassScope scope) {
        return switch (tool) {
            case "query_student_scores" -> scores(resolveArguments(tool, arguments, previous), scope);
            case RANK_TOOL -> rankings(resolveArguments(tool, arguments, previous), scope);
            case "query_student_profile" -> profile(resolveArguments(tool, arguments, previous), scope);
            case "query_timetable" -> timetable(resolveArguments(tool, arguments, previous), scope);
            case FITNESS_TOOL -> fitness(resolveArguments(tool, arguments, previous), scope);
            case REQUEST_TOOL -> requests(resolveArguments(tool, arguments, previous), scope);
            case CREATE_TOOL -> studentCreate(resolveArguments(tool, arguments, previous), scope);
            case CORRECTION_TOOL -> correction(resolveArguments(tool, arguments, previous), scope);
            case SWAP_TOOL -> swap(resolveArguments(tool, arguments, previous), scope);
            case UPDATE_TOOL -> studentEdit(resolveArguments(tool, arguments, previous), scope);
            case "legacy_school_query" -> new Turn(legacy.ancillaryAnswer(prompt, scope), Map.of(), false);
            default -> throw problem(502, "未能识别教务操作，请重试");
        };
    }

    private Map<String, String> readableContext(Object savedContext, ClassScope scope) {
        Map<String, String> query = new LinkedHashMap<>();
        if (savedContext instanceof Map<?, ?> saved) {
            for (String field : FIELDS) copyField(saved, query, field);
            copyField(saved, query, "studentId");
            copyField(saved, query, "queryTool");
            copyField(saved, query, "pendingQuestion");
        }
        if (query.containsKey("studentId")) {
            Map<String, Object> student = store.find("students", query.get("studentId")).orElse(null);
            if (student == null || !scope.allowsClass(text(student, "className"))) return new LinkedHashMap<>();
            rememberStudent(query, student);
        }
        return query;
    }

    private Map<String, String> resolveArguments(String tool, Object suppliedArguments, Map<String, String> previous) {
        if (!(suppliedArguments instanceof Map<?, ?> arguments)
            || !(arguments.get("continuePrevious") instanceof Boolean continuing)) {
            throw problem(502, "模型返回的查询条件无效，请重试");
        }
        Map<String, String> query = new LinkedHashMap<>(continuing ? previous : Map.of());
        if (FITNESS_TOOL.equals(tool) && !FITNESS_TOOL.equals(previous.get("queryTool"))) query.remove("term");
        if (!FITNESS_TOOL.equals(tool)) FITNESS_FIELDS.forEach(query::remove);
        if (!REQUEST_TOOL.equals(tool)) REQUEST_FIELDS.forEach(query::remove);
        boolean samePendingTool = tool.equals(previous.get("queryTool")) && previous.containsKey("pendingQuestion");
        if (!Set.of(UPDATE_TOOL, CREATE_TOOL).contains(tool) || !samePendingTool)
            StudentEditDraft.ARGUMENTS.forEach(query::remove);
        if (!samePendingTool) SUBMISSION_FIELDS.forEach(query::remove);
        query.remove("pendingQuestion");
        query.put("queryTool", tool);
        Map<String, String> supplied = new LinkedHashMap<>();
        for (String field : FIELDS) {
            Object value = arguments.get(field);
            if (value != null && (!(value instanceof String input) || input.length() > 200)) {
                throw problem(502, "模型返回的查询条件无效，请重试");
            }
            copyField(arguments, supplied, field);
        }
        supplied.computeIfPresent("studentNo", (field, value) -> value.toUpperCase(Locale.ROOT));

        // 身份变化后舍弃原来的学生标识，避免把另一位学生的条件带入查询。
        if (!CREATE_TOOL.equals(tool) && (changed(supplied, query, "studentName") || changed(supplied, query, "studentNo"))) {
            query.keySet().removeAll(IDENTITY);
            query.remove("grade");
        } else if (changed(supplied, query, "className")) {
            query.remove("studentId");
            query.remove("studentNo");
            query.remove("grade");
        }
        if (supplied.containsKey("studentName") || supplied.containsKey("studentNo")) query.remove("rankScope");
        query.putAll(supplied);
        if (REQUEST_TOOL.equals(tool)) query.keySet().retainAll(Set.of("queryTool", "requestType", "requestStatus", "requestOwner"));
        if (FITNESS_TOOL.equals(tool)) {
            if (!supplied.containsKey("fitnessType")) {
                if (supplied.containsKey("graduationYear")) query.put("fitnessType", "毕业");
                else if (supplied.containsKey("term")) query.put("fitnessType", "学期");
            }
            if ("毕业".equals(query.get("fitnessType")) && !supplied.containsKey("term")) query.remove("term");
            if ("学期".equals(query.get("fitnessType"))) query.remove("graduationYear");
        }
        return query;
    }

    private Turn fitness(Map<String, String> query, ClassScope scope) {
        return withStudent(query, scope, student -> {
            readQueries.requireFitness(scope, student);
            String term = readQueries.resolveTerm(query.getOrDefault("term", ""));
            if (term == null) return clarify("请提供具体学期，例如 2026 秋季。", query);
            return reply(readQueries.fitness(scope, student, query.getOrDefault("fitnessType", ""), term,
                query.getOrDefault("graduationYear", "")), query);
        });
    }

    private Turn requests(Map<String, String> query, ClassScope scope) {
        return reply(readQueries.requests(scope, query.getOrDefault("requestOwner", ""), query.getOrDefault("requestType", ""),
            query.getOrDefault("requestStatus", "")), query);
    }

    private Turn studentCreate(Map<String, String> query, ClassScope scope) {
        scope.requireWriteAccess("students");
        if (!query.keySet().containsAll(List.of("studentName", "studentNo", "className")))
            return clarify("请提供新生的姓名、学号和完整班级名称。", query);
        var group = classes.byName().values().stream()
            .filter(row -> same(row.className(), query.get("className"))).findFirst().orElse(null);
        if (group == null) return clarify("没有找到该班级，请核对完整班级名称。", query);
        var draft = records.previewStudentCreate(scope, Map.of("name", query.get("studentName"), "studentNo", query.get("studentNo"),
            "grade", group.grade(), "className", group.className(), "gender", query.getOrDefault("newGender", "未填写"),
            "status", query.getOrDefault("newStatus", "在读")));
        return submission(draft);
    }

    private Turn correction(Map<String, String> query, ClassScope scope) {
        scope.requireWriteAccess("corrections");
        if (!query.keySet().containsAll(List.of("subject", "exam", "newScore", "reason")))
            return clarify("请提供学生、考试名称、科目、更正分数和理由。", query);
        return withStudent(query, scope, student -> {
            String term = normalizeTerm(query.getOrDefault("term", ""));
            var grades = store.studentRows("grades", text(student, "id"), "").stream()
                .filter(row -> same(text(row, "subject"), query.get("subject"))).toList();
            var matches = grades.stream()
                .filter(row -> same(text(row, "exam"), query.get("exam")))
                .filter(row -> term.isBlank() || normalizeTerm(text(row, "term")).equals(term)).toList();
            String target = text(student, "name") + "的" + query.get("subject");
            if (matches.size() != 1) {
                String message = matches.isEmpty() ? "未找到指定考试或学期的成绩。" : "匹配到多场考试。";
                String history = examHistory(scope.filter("grades", grades), false);
                query.put("pendingQuestion", "请明确指定学期和考试名称。");
                return reply(message + (history.isEmpty() ? "暂无可查看的" + target + "成绩。"
                    : "以下是" + target + "历史成绩：\n\n" + history) + "\n\n请明确指定学期和考试名称。", query);
            }
            var grade = matches.get(0);
            if (text(grade, "examId").isBlank()) {
                scope.checkWrite("corrections", Map.of("gradeId", text(grade, "id")));
                return reply("该成绩未关联考试，无法确认发布状态，请联系管理员核对。", query);
            }
            try {
                return submission(records.previewCorrection(scope, student, grade, query.get("newScore"), query.get("reason")));
            } catch (ApiProblem ex) {
                if (ex.status == 400) return reply(ex.getMessage(), query);
                if (ex.status == 404) return reply("该成绩已不存在，请重新查询。", query);
                // 更正预览在写权限检查通过后，仅未发布考试返回 409。
                if (ex.status != 409) throw ex;
                String history = examHistory(scope.filter("grades", grades), true);
                if (!history.isEmpty()) query.put("pendingQuestion", "如需更正其他已发布考试，请指定学期和考试名称。");
                return reply("已找到" + target + "成绩：" + gradeLine(grade)
                    + "。该考试当前未发布，无需提交更正审批，可在「教务管理 → 成绩管理」直接修改，"
                    + "或由管理员在「成绩管理 → 成绩明细」发布后再申请更正。\n\n"
                    + (history.isEmpty() ? "暂无其他已发布考试可供更正。"
                        : "如需更正其他已发布考试，请指定学期和考试名称：\n\n" + history), query);
            }
        });
    }

    private String examHistory(List<Map<String, Object>> grades, boolean publishedOnly) {
        var lines = new ArrayList<String>();
        for (var grade : grades) {
            String id = text(grade, "examId");
            if (id.isBlank()) continue;
            boolean published = exams.published(id);
            if (publishedOnly && !published) continue;
            lines.add("- " + gradeLine(grade) + (published ? " · 已发布" : " · 未发布"));
            if (lines.size() == 5) break;
        }
        return String.join("\n", lines);
    }

    private static String gradeLine(Map<String, Object> grade) {
        return text(grade, "term") + " · " + text(grade, "exam") + " · "
            + (Boolean.TRUE.equals(grade.get("absent")) ? "缺考" : text(grade, "score") + " 分");
    }

    private Turn swap(Map<String, String> query, ClassScope scope) {
        scope.requireWriteAccess("swaps");
        if (!query.keySet().containsAll(List.of("className", "term", "week", "fromDay", "fromPeriod", "toDay", "toPeriod", "reason")))
            return clarify("请提供班级、学期、教学周次、原课和目标课分别是星期几第几节，以及换课理由。", query);
        String className = classes.byName().keySet().stream()
            .filter(name -> same(name, query.get("className"))).findFirst().orElse(null);
        if (className == null) return clarify("没有找到该班级，请核对完整班级名称。", query);
        return submission(records.previewSwap(scope, normalizeTerm(query.get("term")), className,
            timetableNumber(query.get("week"), 30, "教学周次"),
            timetableNumber(query.get("fromDay"), 7, "原课星期"), timetableNumber(query.get("fromPeriod"), 12, "原课节次"),
            timetableNumber(query.get("toDay"), 7, "目标星期"), timetableNumber(query.get("toPeriod"), 12, "目标节次"),
            query.get("reason")));
    }

    private static Turn submission(SchoolSubmission draft) {
        var answer = new SchoolQuestion.Reply(draft.previewCard().markdown(), Map.of());
        return new Turn(answer, Map.of(), false, null, draft);
    }

    private static Map<String, Object> localRequestConditions(String prompt) {
        var conditions = new LinkedHashMap<String, Object>();
        conditions.put("continuePrevious", false);
        if (prompt.contains("换课")) conditions.put("requestType", "换课");
        else if (prompt.contains("成绩更正")) conditions.put("requestType", "成绩更正");
        if (prompt.contains("他人") || prompt.contains("别人")) conditions.put("requestOwner", "他人");
        for (String status : List.of("待审核", "已通过", "已驳回", "已过期")) {
            if (prompt.contains(status)) conditions.put("requestStatus", status);
        }
        return conditions;
    }

    private Turn profile(Map<String, String> query, ClassScope scope) {
        return withStudent(query, scope, student -> reply(SchoolQuestion.studentProfile(student), query));
    }

    private Turn studentEdit(Map<String, String> query, ClassScope scope) {
        scope.requireWriteAccess("students");
        var changes = StudentEditDraft.requestedChanges(query);
        if (changes.isEmpty()) return clarify("请说明要修改的姓名、学号、性别或学籍状态，以及新值。", query);
        return withStudent(query, scope, student -> {
            var validated = records.previewStudentEdit(scope, student, changes);
            var draft = StudentEditDraft.create(student, validated, changes);
            StudentEditDraft.ARGUMENTS.forEach(query::remove);
            if (draft.changes().isEmpty()) return reply("档案里的值已经相同。", query);
            return new Turn(new SchoolQuestion.Reply(draft.previewCard().markdown(), Map.of()), query, false, draft);
        });
    }

    private Turn timetable(Map<String, String> query, ClassScope scope) {
        String className = query.getOrDefault("className", "");
        String teacher = query.getOrDefault("teacherName", "");
        if (className.isBlank() && teacher.isBlank()) {
            return clarify("你想查哪个班级或哪位老师的课表？", query);
        }
        if (!className.isBlank()) {
            String canonical = classes.byName().keySet().stream().filter(name -> same(name, className)).findFirst().orElse(null);
            if (canonical == null) return clarify("没有找到这个班级，请核对班级名称。", query);
            if (!scope.allowsClass(canonical)) throw problem(403, "该班级不在当前账号的课表查询范围内");
            query.put("className", canonical);
        }
        int week = query.containsKey("week") ? timetableNumber(query.get("week"), 30, "教学周次") : 0;
        List<Integer> days = query.containsKey("days")
            ? Arrays.stream(query.get("days").split("[,，]", -1)).map(String::strip)
                .map(day -> timetableNumber(day, 7, "星期")).distinct().toList() : List.of();
        String term = normalizeTerm(query.getOrDefault("term", ""));
        String teacherName = "本人".equals(teacher) ? scope.actorName() : teacher;
        return reply(legacy.timetable(className, teacherName, term, week, days, scope), query);
    }

    private static int timetableNumber(String value, int maximum, String label) {
        if (value.matches("[0-9]{1,2}")) {
            int number = Integer.parseInt(value);
            if (number >= 1 && number <= maximum) return number;
        }
        throw problem(400, label + "需为 1 到 " + maximum + " 的数字");
    }

    private Turn scores(Map<String, String> query, ClassScope scope) {
        return withStudent(query, scope, student -> scoresForStudent(query, student, scope));
    }

    private Turn withStudent(Map<String, String> query, ClassScope scope, Function<Map<String, Object>, Turn> answer) {
        String name = query.getOrDefault("studentName", "");
        String number = query.getOrDefault("studentNo", "");
        if (name.isBlank() && number.isBlank()) return clarify("请提供学生姓名或学号。", query);

        String className = query.getOrDefault("className", "");
        List<Map<String, Object>> matches = query.containsKey("studentId")
            ? List.of(scope.require("students", query.get("studentId")))
            : store.findStudents(name, number).stream()
                .filter(row -> className.isBlank() || same(className, text(row, "className"))).toList();
        List<Map<String, Object>> visible = matches.stream()
            .filter(row -> scope.allowsClass(text(row, "className"))).toList();
        if (visible.isEmpty() && !matches.isEmpty()) throw problem(403, "该学生不在当前账号的班级范围内");
        if (visible.isEmpty()) return clarify("没有找到匹配的学生，请核对姓名、学号或班级。", query);
        if (visible.size() > 1) {
            String choices = visible.stream().limit(5)
                .map(row -> "- " + text(row, "className") + " · 学号 " + text(row, "studentNo"))
                .collect(Collectors.joining("\n"));
            return clarify("有多位匹配的学生，请补充班级或学号。\n\n" + choices, query);
        }

        Map<String, Object> student = visible.get(0);
        rememberStudent(query, student);
        return answer.apply(student);
    }

    private Turn scoresForStudent(Map<String, String> query, Map<String, Object> student, ClassScope scope) {
        String exam = query.getOrDefault("exam", "");
        String term = normalizeTerm(query.getOrDefault("term", ""));
        String subject = query.getOrDefault("subject", "");
        List<Map<String, Object>> records = scope.studentRows("grades", text(student, "id"), "").stream()
            .filter(row -> term.isBlank() || normalizeTerm(text(row, "term")).contains(term))
            .toList();
        if (!exam.isBlank()) {
            List<Map<String, Object>> exact = records.stream().filter(row -> same(exam, text(row, "exam"))).toList();
            records = exact.isEmpty()
                ? records.stream().filter(row -> compact(text(row, "exam")).contains(compact(exam))).toList()
                : exact;
        }
        List<Exam> exams = records.stream().map(row -> new Exam(text(row, "term"), text(row, "exam"))).distinct().toList();
        if (exams.size() > 1) {
            String choices = exams.stream().limit(5).map(item -> "- " + item.term() + " · " + item.name())
                .collect(Collectors.joining("\n"));
            return clarify("找到了多场考试，你要查哪一场？\n\n" + choices, query);
        }
        if (exams.size() == 1) {
            query.put("term", exams.get(0).term());
            query.put("exam", exams.get(0).name());
        }
        List<Map<String, Object>> grades = records.stream()
            .filter(row -> subject.isBlank() || same(subject, text(row, "subject"))).toList();
        String answer = grades.isEmpty() ? emptyScores(query) : SchoolQuestion.scoreSummary(student, grades);
        return reply(answer, query);
    }

    private Turn rankings(Map<String, String> query, ClassScope scope) {
        if ("all".equals(query.get("rankScope"))) {
            List.of("studentId", "studentName", "studentNo").forEach(query::remove);
            return showRankings(query, scope, "");
        }
        if (!query.containsKey("studentName") && !query.containsKey("studentNo")) {
            return clarify("你要查哪位学生，还是查看有权限班级的全部学生？请提供姓名、学号，或回复「全部」。", query);
        }
        return withStudent(query, scope, student -> showRankings(query, scope, text(student, "id")));
    }

    private Turn showRankings(Map<String, String> query, ClassScope scope, String studentId) {
        String classroom = query.getOrDefault("className", "");
        String grade = query.getOrDefault("grade", "");
        var classrooms = classes.list(scope).stream()
            .filter(row -> classroom.isBlank() || same(classroom, row.className()))
            .filter(row -> grade.isBlank() || same(grade, row.grade())).toList();
        if (classrooms.isEmpty()) throw problem(403, "当前账号没有所查班级或年级的访问权限");
        Set<String> grades = classrooms.stream().map(SchoolClasses.SchoolClass::grade).collect(Collectors.toSet());

        String term = normalizeTerm(query.getOrDefault("term", ""));
        String examName = compact(query.getOrDefault("exam", ""));
        var candidates = exams.list().stream().filter(exam -> grades.contains(exam.grade()))
            .filter(exam -> term.isBlank() || normalizeTerm(exam.term()).contains(term))
            .filter(exam -> examName.isBlank() || compact(exam.name()).contains(examName)).toList();
        if (candidates.isEmpty()) return clarify("没有找到符合条件的考试，请核对学期或考试名称。", query);
        var visible = candidates.stream().filter(exam -> !SchoolExams.visibleSubjects(scope, exam,
            classrooms.stream().filter(row -> exam.grade().equals(row.grade())).toList()).isEmpty()).toList();
        if (visible.isEmpty()) throw problem(403, "当前账号没有所查考试的科目权限");

        // 考试没有考试日期。有多场同学期考试时，由老师选择具体考试。
        if (examName.isBlank() && visible.stream().allMatch(exam -> normalizeTerm(exam.term()).matches("\\d{4}(春季|秋季)"))) {
            String latestTerm = visible.stream().map(exam -> normalizeTerm(exam.term())).max(String::compareTo).orElseThrow();
            visible = visible.stream().filter(exam -> normalizeTerm(exam.term()).equals(latestTerm)).toList();
        }
        if (visible.size() > 1) {
            String choices = visible.stream().limit(5).map(exam -> "- " + exam.term() + " · " + exam.grade() + " · " + exam.name())
                .collect(Collectors.joining("\n"));
            return clarify("找到多场考试，请补充学期、年级或考试名称。\n\n" + choices, query);
        }

        var exam = visible.get(0);
        Set<String> readableClasses = classrooms.stream().filter(row -> exam.grade().equals(row.grade()))
            .map(SchoolClasses.SchoolClass::className)
            .filter(name -> exam.subjects().stream().allMatch(subject -> scope.readsCourse(name, subject.name())))
            .collect(Collectors.toSet());
        if (readableClasses.isEmpty()) throw problem(403, "当前账号没有查看这场考试全部科目的权限，无法查看总分排名");
        var summary = examResults.summary(scope, exam.id());
        String rows = summary.rows().stream().filter(row -> readableClasses.contains(row.className()))
            .filter(row -> studentId.isBlank() || studentId.equals(row.studentId()))
            .map(SchoolChatAgent::rankingLine).collect(Collectors.joining("\n"));
        query.put("term", exam.term());
        query.put("exam", exam.name());
        query.put("grade", exam.grade());
        String heading = exam.term() + " · " + exam.grade() + " · " + exam.name();
        return reply("### " + heading + " 总分排名\n\n"
            + (rows.isEmpty() ? "当前范围内没有这场考试的成绩记录。" : rows)
            + "\n\n来源：教务成绩管理 · 考试汇总。", query);
    }

    private static String rankingLine(ExamResults.StudentResult row) {
        String student = "- " + row.name() + " · " + row.className();
        if (row.total() == null) return student + " · 分数未齐，暂未排名";
        String total = row.total().stripTrailingZeros().toPlainString();
        String gradeRank = row.gradeRank() == null ? "" : " · 年级第 " + row.gradeRank() + " 名";
        return student + " · 总分 " + total + " 分 · 班级第 " + row.classRank() + " 名" + gradeRank;
    }

    private static Turn reply(String answer, Map<String, String> query) {
        return new Turn(new SchoolQuestion.Reply(answer, Map.of()), query, false);
    }

    private static String emptyScores(Map<String, String> query) {
        String filters = List.of("studentName", "term", "exam", "subject").stream()
            .map(query::get).filter(value -> value != null && !value.isBlank()).collect(Collectors.joining(" · "));
        return "没有找到符合条件的成绩记录（" + filters + "）。\n\n来源：教务成绩管理。";
    }

    private static void rememberStudent(Map<String, String> query, Map<String, Object> student) {
        query.put("studentId", text(student, "id"));
        query.put("studentName", text(student, "name"));
        query.put("studentNo", text(student, "studentNo"));
        query.put("className", text(student, "className"));
    }

    private static boolean changed(Map<String, String> supplied, Map<String, String> previous, String field) {
        return supplied.containsKey(field) && !same(supplied.get(field), previous.getOrDefault(field, ""));
    }

    private static void copyField(Map<?, ?> source, Map<String, String> target, String field) {
        if (source.get(field) instanceof String value && !value.isBlank()) target.put(field, value.strip());
    }

    private static boolean same(String first, String second) {
        return compact(first).equals(compact(second));
    }

    private static String compact(String value) {
        return value.replaceAll("\\s+", "");
    }

    static String normalizeTerm(String term) {
        return compact(term).replace("今年", Year.now().toString()).replace("学期", "").replace("年", "")
            .replace("春天", "春季").replace("秋天", "秋季");
    }

    private static Turn clarify(String question, Map<String, String> query) {
        int optionsStart = question.indexOf("\n\n");
        query.put("pendingQuestion", optionsStart < 0 ? question : question.substring(0, optionsStart));
        return new Turn(new SchoolQuestion.Reply(question, Map.of()), query, true);
    }

    final class ToolTurn implements AutoCloseable {
        private final UUID ticket = UUID.randomUUID();
        private final String prompt;
        private final Map<String, String> previous;
        private final String lastTeachingQuestion;
        private final Supplier<ClassScope> currentScope;
        private volatile Turn outcome;
        private volatile RuntimeException failure;

        ToolTurn(String prompt, Map<String, String> previous, String lastTeachingQuestion, Supplier<ClassScope> currentScope) {
            this.prompt = prompt;
            this.previous = previous;
            this.lastTeachingQuestion = lastTeachingQuestion;
            this.currentScope = currentScope;
        }

        Map<String, Object> modelContext() {
            var context = new LinkedHashMap<>(previous);
            context.remove("studentId");
            if (!lastTeachingQuestion.isEmpty()) context.put("lastTeachingQuestion", lastTeachingQuestion);
            return Map.of("ticket", ticket, "context", context);
        }

        Turn offlineAnswer() {
            if (prompt.contains("体测") || prompt.contains("体育测试")) {
                return SchoolChatAgent.this.execute(FITNESS_TOOL,
                    SchoolQuestion.localFitnessConditions(prompt, FITNESS_TOOL.equals(previous.get("queryTool"))),
                    prompt, previous, currentScope.get());
            }
            if ((prompt.contains("换课") || prompt.contains("成绩更正") || prompt.contains("我提交的申请"))
                && (prompt.contains("申请") || prompt.contains("进度"))) {
                return SchoolChatAgent.this.execute(REQUEST_TOOL, localRequestConditions(prompt), prompt, previous, currentScope.get());
            }
            if (legacy.routesExamRanking(prompt)) {
                return reply("请在「教务管理 → 成绩管理 → 考试汇总」中选择考试查看总分排名。", Map.of());
            }
            return legacy.routesOfflineChat(prompt) ? new Turn(legacy.answer(prompt, currentScope.get()), Map.of(), false) : null;
        }

        synchronized Map<String, String> execute(String tool, Map<String, Object> arguments) {
            if (outcome != null || failure != null) return Map.of("status", "already_executed");
            String status;
            try {
                outcome = SchoolChatAgent.this.execute(tool, arguments, prompt, previous, currentScope.get());
                // 查询结果留在当前 Java 请求中，MCP 只把状态交给 DSH。
                status = outcome.status();
            } catch (RuntimeException ex) {
                failure = ex;
                status = ex instanceof ApiProblem problem && problem.status == 403 ? "forbidden" : "failed";
            }
            LOG.info("school_tool={} status={}", tool, status);
            return Map.of("status", status);
        }

        Turn result() {
            if (failure != null) throw failure;
            return outcome;
        }

        @Override
        public void close() { activeTurns.remove(ticket); }
    }

    record Turn(SchoolQuestion.Reply reply, Map<String, String> context, boolean needsInput, StudentEditDraft studentEdit,
                SchoolSubmission schoolSubmission) {
        Turn(SchoolQuestion.Reply reply, Map<String, String> context, boolean needsInput, StudentEditDraft studentEdit) {
            this(reply, context, needsInput, studentEdit, null);
        }
        Turn(SchoolQuestion.Reply reply, Map<String, String> context, boolean needsInput) {
            this(reply, context, needsInput, null);
        }

        SchoolPreviewCard previewCard() {
            if (studentEdit != null) return studentEdit.previewCard();
            return schoolSubmission == null ? null : schoolSubmission.previewCard();
        }

        String status() {
            if (studentEdit != null || schoolSubmission != null) return "needs_confirmation";
            return needsInput ? "needs_input" : "completed";
        }
    }

    private record Exam(String term, String name) { }
}
