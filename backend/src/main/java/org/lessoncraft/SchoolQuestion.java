package org.lessoncraft;

import org.springframework.stereotype.Component;

import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
import java.util.stream.IntStream;

import static org.lessoncraft.ApiProblem.text;

@Component
class SchoolQuestion {
    private static final Pattern PREFIX = Pattern.compile("^(?:请问|请|我想|帮我|给我|查一下|查一查|查询|查看|查|看看|生成|学生|姓名[为是]?|的|[，、：:]){0,8}");
    private static final String SUBJECT = "道德与法治|思想政治|信息技术|通用技术|语文|数学|英语|外语|物理|化学|生物|历史|地理|政治|科学|体育|音乐|美术";
    private static final String EXAM = "期中|期末|月考|单元测试|单元考|模拟考试|模考|一模|二模|三模|补考|重修";
    private static final Pattern SUBJECT_PATTERN = Pattern.compile(SUBJECT);
    private static final Pattern EXAM_PATTERN = Pattern.compile(EXAM);
    private static final Pattern TERM = Pattern.compile("(?:20\\d{2})(?:春季|秋季)");
    private static final Pattern CLASS = Pattern.compile("(?:[一二三四五六七八九]年级|[初高][一二三])\\d{1,2}班");
    private static final Pattern STUDENT_NO = Pattern.compile("学号[为是：:=]?([A-Za-z0-9_-]{1,32})(?![A-Za-z0-9_-])");
    private static final Pattern GRADUATION_YEAR = Pattern.compile("(20\\d{2}|2100)年");
    private static final Pattern NAME = Pattern.compile(
        "^[「“]?([\\p{IsHan}]{2,4}?|[\\p{IsHan}]{1,12}·[\\p{IsHan}]{1,12}?)[」”]?"
        + "(?=同学|的|[，、。？?]|" + SUBJECT + "|" + EXAM
        + "|20\\d{2}|成绩|分数|档案|学籍|信息|资料|考了|得了|学情报告|学情分析|所在班级|在哪个班|体测)");
    private static final Pattern SCORES = Pattern.compile("成绩|分数|多少分|考了|得了");
    private static final Pattern EXAM_RANK = Pattern.compile("总分|排名|名次");
    private static final Pattern STUDENT = Pattern.compile("学号|档案|学籍|学生信息|学生资料|所在班级|哪个班");
    private static final Pattern WEEK = Pattern.compile("第(\\d{1,2})周");
    private static final Pattern TEACHER = Pattern.compile("^([\\p{IsHan}·]{1,16}老师)(?:的|在.*的)?课表");
    private static final String DAYS = "一二三四五六日";
    private static final int MAX_ROWS = 30;
    private final RecordStore store;
    private final StudyReport report;
    private final SchoolTimetable timetable;

    SchoolQuestion(RecordStore store, StudyReport report, SchoolTimetable timetable) {
        this.store = store;
        this.report = report;
        this.timetable = timetable;
    }

    boolean routesOfflineChat(String prompt) {
        String question = compact(prompt);
        return management(question) || question.contains("学情报告") || question.contains("学情分析")
            || question.contains("课表")
            || ((matches(SCORES, question) || matches(STUDENT, question)) && !studentKey(question).isEmpty());
    }

    boolean routesExamRanking(String prompt) {
        String question = compact(prompt);
        return matches(EXAM_RANK, question) && (matches(SCORES, question)
            || question.contains("考试") || question.contains("学生") || question.contains("班"));
    }

    Reply answer(String prompt, ClassScope scope) {
        return answer(prompt, scope, true);
    }

    Reply ancillaryAnswer(String prompt, ClassScope scope) {
        return answer(prompt, scope, false);
    }

    private Reply answer(String prompt, ClassScope scope, boolean allowScores) {
        String question = compact(prompt);
        if (management(question)) {
            if (!scope.canMaintainRoster()) {
                return plain("在「教务管理 → 学生管理」可以查阅权限范围内的学生。学生录入和导入由管理员或负责该班的班主任办理。");
            }
            String instructions = scope.admin()
                ? "在「教务管理 → 学生管理」选择年级和班级。单个学生用「新增记录」，批量录入先下载 Excel 模板，再上传预览。确认学号、班级及冲突提示后提交。"
                : "在「教务管理 → 学生管理」查找负责班级的学生。在有权限的班级范围内，核对学号和班级后可使用录入或导入功能。";
            return plain(instructions);
        }
        if (question.contains("课表")) return plain(timetable(question, scope));

        boolean isReport = report.matches(question);
        boolean isScores = matches(SCORES, question);
        if (isScores && !isReport && !allowScores) return plain("请明确要查的学生和成绩。");
        if (!isReport && !isScores && !matches(STUDENT, question)) {
            return plain("可以查询一名学生的档案、成绩或学情报告，也可以查班级课表。请提供学号或完整姓名，如「查学号 S001 的期中数学成绩」。");
        }
        String number = firstGroup(STUDENT_NO, question).toUpperCase(Locale.ROOT);
        String name = number.isEmpty() ? studentKey(question) : "";
        if (number.isEmpty() && name.isEmpty()) {
            return plain("请提供一位学生的完整姓名或学号，例如「生成林知远的学情报告」。如遇同名，请补充班级。");
        }
        String className = firstMatch(CLASS, question);
        List<Map<String, Object>> students = store.findStudents(name, number).stream()
            .filter(row -> className.isEmpty() || compact(text(row, "className")).equals(className))
            .toList();
        if (students.isEmpty()) return plain("没有匹配的学生档案，请核对姓名、学号或班级。");
        if (students.size() > 1) return plain("找到多条匹配档案，请补充学号或班级。");
        Map<String, Object> student = students.get(0);
        // 先确认当前账号的班级范围，再读取该学生的成绩。
        scope.check("students", student);
        if (!isScores && !isReport) {
            return plain(studentProfile(student));
        }
        List<Map<String, Object>> records = scope.studentRows("grades", text(student, "id"), "");
        List<Map<String, Object>> grades = matchingGrades(question, records);
        if (isReport) {
            if (grades.isEmpty()) {
                return plain(records.isEmpty()
                    ? text(report.prepare(student, grades), "summary")
                    : "该学生没有符合所问学期、考试或学科的成绩。");
            }
            return new Reply("", report.prepare(student, grades));
        }
        return plain(scoreSummary(student, grades));
    }

    private List<Map<String, Object>> matchingGrades(String question, List<Map<String, Object>> records) {
        String term = firstMatch(TERM, question);
        List<String> subjects = SUBJECT_PATTERN.matcher(question).results().map(m -> m.group()).distinct().toList();
        List<String> exams = EXAM_PATTERN.matcher(question).results().map(m -> m.group()).distinct().toList();
        return records.stream()
            .filter(row -> term.isEmpty() || compact(text(row, "term")).contains(term))
            .filter(row -> subjects.isEmpty() || subjects.contains(compact(text(row, "subject"))))
            .filter(row -> exams.stream().allMatch(compact(text(row, "exam"))::contains))
            .toList();
    }

    static String studentProfile(Map<String, Object> student) {
        return "### 学生档案\n\n- 姓名：" + text(student, "name") + "\n- 学号：" + text(student, "studentNo")
            + "\n- 班级：" + text(student, "className") + "\n- 性别：" + text(student, "gender")
            + "\n- 学籍状态：" + text(student, "status") + "\n\n来源：教务学生管理。";
    }

    static String scoreSummary(Map<String, Object> student, List<Map<String, Object>> grades) {
        if (grades.isEmpty()) return "该学生没有符合查询条件的成绩记录。";
        String lines = grades.stream().limit(MAX_ROWS).map(row -> "- " + text(row, "term") + " · "
            + text(row, "exam") + " · " + text(row, "subject") + " **"
            + (Boolean.TRUE.equals(row.get("absent")) ? "缺考" : text(row, "score") + " 分") + "**")
            .collect(Collectors.joining("\n"));
        String limit = grades.size() > MAX_ROWS ? "\n\n仅显示前 30 条，请补充学期或考试缩小范围。" : "";
        return "### " + text(student, "name") + " · 成绩\n\n" + lines + limit + "\n\n来源：教务成绩管理。";
    }

    private String timetable(String question, ClassScope scope) {
        String className = firstMatch(CLASS, question);
        String teacher = firstGroup(TEACHER, withoutPrefix(question));
        if (className.isEmpty() && teacher.isEmpty()) return "请提供班级或教师姓名，例如「六年级 1 班周一的课表」。";
        String term = firstMatch(TERM, question);
        String requestedWeek = firstGroup(WEEK, question);
        int week = requestedWeek.isEmpty() ? 0 : Integer.parseInt(requestedWeek);
        if (!requestedWeek.isEmpty() && (week < 1 || week > 30)) return "请提供 1 到 30 的教学周次。";
        List<Integer> days = IntStream.range(0, DAYS.length())
            .filter(i -> question.contains("周" + DAYS.charAt(i)) || question.contains("星期" + DAYS.charAt(i))
                || (i == 6 && (question.contains("周天") || question.contains("星期天"))))
            .map(i -> i + 1).boxed().toList();
        return timetable(className, teacher, term, week, days, scope);
    }

    String timetable(String className, String teacher, String term, int week, List<Integer> days, ClassScope scope) {
        String classKey = compact(className);
        String teacherKey = compact(teacher);
        String termKey = compact(term).replace("年", "");
        List<Map<String, Object>> rows = scope.filter("timetable", timetable.rows()).stream()
            .filter(row -> classKey.isEmpty() || compact(text(row, "className")).equals(classKey))
            .filter(row -> teacherKey.isEmpty() || compact(text(row, "teacher")).equals(teacherKey))
            .filter(row -> termKey.isEmpty() || compact(text(row, "term")).replace("年", "").contains(termKey))
            .filter(row -> days.isEmpty() || days.contains(row.get("day")))
            .filter(row -> week == 0 ? SchoolTimetable.hasWeeks(row) : SchoolTimetable.inWeek(row, week))
            .sorted(Comparator.<Map<String, Object>>comparingInt(row -> (Integer) row.get("day"))
                .thenComparingInt(row -> (Integer) row.get("period"))).toList();
        if (rows.isEmpty()) return "在当前账号的班级权限范围内，没有符合查询条件的课次。";
        String lines = rows.stream().limit(MAX_ROWS).map(row -> "- " + text(row, "className") + " · 周"
            + DAYS.charAt((Integer) row.get("day") - 1) + (Integer.valueOf(0).equals(row.get("period")) ? "早自习" : "第 " + text(row, "period") + " 节") + " · " + text(row, "subject")
            + " · " + text(row, "teacher") + " · " + text(row, "term") + " 第 " + text(row, "weekFrom")
            + "–" + text(row, "weekTo") + " 周（" + text(row, "parity") + "）"
            + (week == 0 && row.containsKey("excludedWeeks") ? " · 已调整周次 " + row.get("excludedWeeks") : ""))
            .collect(Collectors.joining("\n"));
        String limit = rows.size() > MAX_ROWS ? "\n\n仅显示前 30 条，请补充学期或星期缩小范围。" : "";
        return "### 课表\n\n" + lines + limit + "\n\n来源：教务课表管理。";
    }

    private static boolean management(String question) {
        return question.contains("学生管理") || question.contains("导入学生") || question.contains("新增学生");
    }

    private static String studentKey(String question) {
        String number = firstGroup(STUDENT_NO, question);
        if (!number.isEmpty()) return number;
        return firstGroup(NAME, withoutPrefix(CLASS.matcher(question).replaceAll("")));
    }

    static Map<String, Object> localFitnessConditions(String prompt, boolean continuing) {
        String question = compact(prompt);
        String number = firstGroup(STUDENT_NO, question);
        String name = number.isEmpty() ? studentKey(question) : "";
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("continuePrevious", continuing && number.isEmpty() && name.isEmpty());
        if (!number.isEmpty()) result.put("studentNo", number);
        if (!name.isEmpty()) result.put("studentName", name);
        String className = firstMatch(CLASS, question);
        if (!className.isEmpty()) result.put("className", className);
        String term = firstMatch(TERM, question);
        if (term.isEmpty()) {
            term = List.of("上学期", "上一学期", "上个学期", "本学期", "这学期", "这个学期").stream()
                .filter(question::contains).findFirst().orElse("");
        }
        if (!term.isEmpty()) result.put("term", term);
        if (question.contains("毕业体测")) {
            result.put("fitnessType", "毕业");
            String year = firstGroup(GRADUATION_YEAR, question);
            if (!year.isEmpty()) result.put("graduationYear", year);
        } else if (question.contains("学期体测")) {
            result.put("fitnessType", "学期");
        }
        return result;
    }

    private static String withoutPrefix(String question) {
        return PREFIX.matcher(question).replaceFirst("");
    }

    private static boolean matches(Pattern pattern, String question) {
        return pattern.matcher(question).find();
    }

    private static String firstMatch(Pattern pattern, String question) {
        var match = pattern.matcher(question);
        return match.find() ? match.group() : "";
    }

    private static String firstGroup(Pattern pattern, String question) {
        var match = pattern.matcher(question);
        return match.find() ? match.group(1) : "";
    }

    private static String compact(String value) {
        return value.replaceAll("\\s+", "");
    }

    private static Reply plain(String answer) {
        return new Reply(answer, Map.of());
    }

    record Reply(String answer, Map<String, Object> report) { }
}
