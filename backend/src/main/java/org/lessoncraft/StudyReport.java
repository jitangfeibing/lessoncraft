package org.lessoncraft;

import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.lessoncraft.ApiProblem.text;

@Component
class StudyReport {
    boolean matches(String prompt) {
        return prompt.contains("学情报告") || prompt.contains("学情分析")
            || (prompt.contains("成绩") && prompt.contains("分析"));
    }

    Map<String, Object> prepare(Map<String, Object> student, List<Map<String, Object>> rows) {
        StringBuilder summary = new StringBuilder()
            .append("### ").append(student.get("name")).append(" · 学情报告\n\n")
            .append("**班级** ").append(student.get("className")).append("\n\n");
        if (rows.isEmpty()) {
            summary.append("这位学生暂无已录入成绩。录入成绩后可以重新生成报告。");
            return result(summary.toString(), List.of());
        }

        List<Map<String, Object>> evidence = rows.stream().filter(row -> row.get("score") instanceof Number).map(row -> Map.of(
            "term", row.get("term"), "exam", row.get("exam"), "subject", row.get("subject"), "score", row.get("score")
        )).toList();
        Map<String, List<String>> scoresByExam = new LinkedHashMap<>();
        Set<String> subjects = new LinkedHashSet<>();
        // 数据摘要直接使用成绩记录，模型只负责提出学习建议。
        for (Map<String, Object> row : rows) {
            String exam = row.get("term") + " · " + row.get("exam");
            String subject = text(row, "subject");
            subjects.add(subject);
            scoresByExam.computeIfAbsent(exam, ignored -> new ArrayList<>())
                .add(subject + " " + (Boolean.TRUE.equals(row.get("absent")) ? "缺考" : text(row, "score") + " 分"));
        }
        summary.append("### 成绩概览\n\n共 ").append(scoresByExam.size()).append(" 组考试、")
            .append(subjects.size()).append(" 门学科、").append(rows.size()).append(" 条记录。\n\n");
        scoresByExam.forEach((exam, scores) -> summary.append("- **").append(exam)
            .append("**　").append(String.join("，", scores)).append("\n"));
        summary.append("\n来源：教务成绩管理。范围为该学生已录入的成绩。\n\n");
        if (scoresByExam.size() == 1) summary.append("当前只有一组考试记录，暂无法判断成绩变化趋势。\n");
        return result(summary.toString(), evidence);
    }

    private Map<String, Object> result(String summary, List<Map<String, Object>> evidence) {
        return Map.of("summary", summary, "evidence", evidence);
    }
}
