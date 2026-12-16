package org.lessoncraft;

import org.springframework.stereotype.Service;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@Service
class SchoolReadQueries {
    private static final int LIMIT = 10;
    private static final Map<String, String> REQUESTS = Map.of("换课", "swaps", "成绩更正", "corrections");
    private static final Set<String> STATUSES = Set.of("待审核", "已通过", "已驳回", "已过期");
    private final RecordStore store;

    SchoolReadQueries(RecordStore store) {
        this.store = store;
    }

    void requireFitness(ClassScope scope, Map<String, Object> student) {
        scope.check("fitness", Map.of("studentId", text(student, "id")));
    }

    String resolveTerm(String term) {
        String value = term.replaceAll("\\s+", "");
        boolean past = Set.of("上学期", "上一学期", "上个学期").contains(value);
        if (!past && !Set.of("本学期", "这学期", "这个学期").contains(value)) return term;
        String today = LocalDate.now().toString();
        var terms = store.list(SchoolComments.TERMS).stream()
            .filter(row -> past ? text(row, "endDate").compareTo(today) < 0
                : text(row, "startDate").compareTo(today) <= 0 && text(row, "endDate").compareTo(today) >= 0)
            .sorted(Comparator.<Map<String, Object>, String>comparing(row -> text(row, "endDate")).reversed()).toList();
        if (terms.isEmpty()) return null;
        if (terms.size() > 1 && (!past || text(terms.get(0), "endDate").equals(text(terms.get(1), "endDate")))) return null;
        return text(terms.get(0), "term");
    }

    String fitness(ClassScope scope, Map<String, Object> student, String type, String term, String year) {
        if (!type.isEmpty() && !Set.of("学期", "毕业").contains(type)) throw problem(400, "请选择学期体测或毕业体测");
        if (!year.isEmpty() && !year.matches("20\\d{2}|2100")) throw problem(400, "请提供四位毕业年份");
        String normalized = SchoolChatAgent.normalizeTerm(term);
        var rows = scope.studentRows("fitness", text(student, "id"), "").stream()
            .filter(row -> type.isEmpty() || type.equals(row.get("type")))
            .filter(row -> year.isEmpty() || year.equals(text(row, "graduationYear")))
            .filter(row -> normalized.isEmpty() || SchoolChatAgent.normalizeTerm(text(row, "term")).contains(normalized))
            .toList();
        String selected = List.of(type.isEmpty() ? "" : type + "体测", term, year.isEmpty() ? "" : "毕业 " + year + " 年")
            .stream().filter(value -> !value.isBlank()).collect(Collectors.joining(" · "));
        String title = "### " + text(student, "name") + " · 体测记录";
        if (!selected.isEmpty()) title += "\n\n查询范围：" + selected;
        String body = rows.isEmpty() ? "没有找到符合条件的体测记录。"
            : rows.stream().limit(LIMIT).map(SchoolReadQueries::fitnessLine).collect(Collectors.joining("\n"));
        return title + "\n\n" + body + limit(rows.size()) + "\n\n来源：教务体测成绩。";
    }

    String requests(ClassScope scope, String owner, String type, String status) {
        if (!owner.isEmpty() && !"本人".equals(owner)) throw problem(403, "教务问答只查询本人提交的申请");
        if (!type.isEmpty() && !REQUESTS.containsKey(type)) throw problem(400, "请选择换课或成绩更正申请");
        if (!status.isEmpty() && !STATUSES.contains(status)) throw problem(400, "请选择有效的申请状态");
        List<RequestRow> rows = new ArrayList<>();
        REQUESTS.forEach((label, bucket) -> {
            if (!type.isEmpty() && !type.equals(label)) return;
            for (var row : scope.filter(bucket, store.applicantRows(bucket, scope.actorId()))) {
                if (status.isEmpty() || status.equals(row.get("status"))) rows.add(new RequestRow(label, row));
            }
        });
        rows.sort(Comparator.<RequestRow, String>comparing(row -> text(row.record(), "submittedAt")).reversed());
        String body = rows.isEmpty() ? "没有符合条件且当前可查看的本人申请。"
            : rows.stream().limit(LIMIT).map(SchoolReadQueries::requestLine).collect(Collectors.joining("\n"));
        return "### 我提交的申请\n\n" + body + limit(rows.size()) + "\n\n来源：教务换课申请、成绩更正。";
    }

    private static String fitnessLine(Map<String, Object> row) {
        String archive = "毕业".equals(row.get("type")) ? text(row, "graduationYear") + " 年毕业体测" : text(row, "term") + " · 学期体测";
        if ("缺测".equals(row.get("measurementStatus"))) return "- " + archive + " · 缺测" + metrics(row);
        String score = text(row, "score");
        String level = text(row, "level");
        return "- " + archive + " · " + (score.isEmpty() ? "总分未录入" : "总分 " + score + " 分")
            + (level.isEmpty() ? "" : " · 演示等级 " + level) + metrics(row);
    }

    private static String metrics(Map<String, Object> row) {
        StringBuilder result = new StringBuilder();
        appendMetric(result, row, "height", "身高", " cm");
        appendMetric(result, row, "weight", "体重", " kg");
        appendMetric(result, row, "vitalCapacity", "肺活量", " mL");
        appendMetric(result, row, "bmi", "BMI", "");
        return result.toString();
    }

    private static void appendMetric(StringBuilder result, Map<String, Object> row, String key, String label, String unit) {
        if (row.get(key) instanceof Number metric) result.append(" · ").append(label).append(' ').append(metric).append(unit);
    }

    private static String requestLine(RequestRow request) {
        var row = request.record();
        String detail = text(row, "detail").replaceAll("\\s+", " ").strip();
        if (detail.length() > 120) detail = detail.substring(0, 120) + "…";
        return "- " + request.label() + " · " + text(row, "status")
            + (row.get("week") instanceof Number week ? " · 第 " + week + " 周" : "")
            + dateLabel(row, "submittedAt", "提交") + dateLabel(row, "reviewedAt", "审核")
            + (detail.isEmpty() ? "" : " · " + detail);
    }

    private static String dateLabel(Map<String, Object> row, String key, String label) {
        String date = text(row, key);
        return date.length() >= 10 ? " · " + label + " " + date.substring(0, 10) : "";
    }

    private static String limit(int size) {
        return size > LIMIT ? "\n\n仅显示最近 " + LIMIT + " 条，请补充筛选条件查看。" : "";
    }

    private record RequestRow(String label, Map<String, Object> record) { }
}
