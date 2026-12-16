package org.lessoncraft;

import org.springframework.stereotype.Service;

import java.math.BigDecimal;
import java.util.*;
import java.util.stream.Collectors;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@Service
class ExamResults {
    private final SchoolExams exams;
    private final SchoolClasses classes;
    private final RecordStore store;

    ExamResults(SchoolExams exams, SchoolClasses classes, RecordStore store) {
        this.exams = exams;
        this.classes = classes;
        this.store = store;
    }

    Summary summary(ClassScope scope, String examId) {
        var exam = exams.list().stream().filter(item -> item.id().equals(examId)).findFirst()
            .orElseThrow(() -> problem(404, "找不到可查看的考试"));
        var classrooms = classes.list(scope).stream().filter(row -> exam.grade().equals(row.grade())).toList();
        var subjects = SchoolExams.visibleSubjects(scope, exam, classrooms);
        if (subjects.isEmpty()) throw problem(404, "找不到可查看的考试");

        Map<String, Map<String, Object>> students = scope.list("students").stream()
            .filter(row -> exam.grade().equals(row.get("grade")))
            .collect(Collectors.toMap(row -> text(row, "id"), row -> row));
        Map<String, SchoolExams.Subject> required = exam.subjects().stream()
            .collect(Collectors.toMap(SchoolExams.Subject::id, subject -> subject));
        Map<String, Map<String, Mark>> marksByStudent = new HashMap<>();
        for (var grade : store.examRows(examId)) {
            String studentId = text(grade, "studentId");
            String subjectId = text(grade, "examSubjectId");
            var student = students.get(studentId);
            var subject = required.get(subjectId);
            if (student == null || subject == null || !scope.readsCourse(text(student, "className"), subject.name())) continue;
            marksByStudent.computeIfAbsent(studentId, ignored -> new HashMap<>()).putIfAbsent(subjectId, mark(grade));
        }

        List<StudentResult> ordered = marksByStudent.entrySet().stream()
            .map(entry -> result(scope, exam, students.get(entry.getKey()), entry.getValue()))
            .sorted(Comparator.comparing(StudentResult::total, Comparator.nullsLast(Comparator.reverseOrder()))
                .thenComparing(StudentResult::studentNo).thenComparing(StudentResult::studentId))
            .toList();
        boolean showGradeRank = scope.readsWholeGrade(exam.grade());
        Map<String, Integer> gradeRanks = showGradeRank ? ranks(ordered) : Map.of();
        Map<String, Integer> classRanks = new HashMap<>();
        ordered.stream().collect(Collectors.groupingBy(StudentResult::className)).values()
            .forEach(group -> classRanks.putAll(ranks(group)));
        List<StudentResult> results = ordered.stream().map(row -> new StudentResult(row.studentId(), row.studentNo(), row.name(),
            row.className(), row.marks(), row.total(), classRanks.get(row.studentId()), gradeRanks.get(row.studentId()))).toList();
        return new Summary(subjects, showGradeRank, results);
    }

    private static StudentResult result(ClassScope scope, SchoolExams.Exam exam, Map<String, Object> student, Map<String, Mark> recorded) {
        String classroom = text(student, "className");
        Map<String, Mark> marks = new LinkedHashMap<>();
        for (var subject : exam.subjects()) {
            if (scope.readsCourse(classroom, subject.name()))
                marks.put(subject.id(), recorded.getOrDefault(subject.id(), new Mark("未录入", null)));
        }
        BigDecimal total = null;
        // 只有权限覆盖全部应考科目且各科已录分时，才可以汇总和排名。
        if (marks.size() == exam.subjects().size() && marks.values().stream().allMatch(item -> item.score() != null)) {
            total = marks.values().stream().map(Mark::score).reduce(BigDecimal.ZERO, BigDecimal::add);
        }
        return new StudentResult(text(student, "id"), text(student, "studentNo"), text(student, "name"), classroom,
            marks, total, null, null);
    }

    private static Mark mark(Map<String, Object> grade) {
        if (Boolean.TRUE.equals(grade.get("absent"))) return new Mark("缺考", null);
        if (grade.get("score") instanceof Number score) return new Mark("已录分", new BigDecimal(score.toString()));
        return new Mark("未录入", null);
    }

    private static Map<String, Integer> ranks(List<StudentResult> ordered) {
        Map<String, Integer> result = new HashMap<>();
        BigDecimal previous = null;
        int rank = 0;
        for (int index = 0; index < ordered.size(); index++) {
            var row = ordered.get(index);
            if (row.total() == null) break;
            if (previous == null || row.total().compareTo(previous) != 0) rank = index + 1;
            result.put(row.studentId(), rank);
            previous = row.total();
        }
        return result;
    }

    record Summary(List<SchoolExams.Subject> subjects, boolean showGradeRank, List<StudentResult> rows) { }
    record Mark(String state, BigDecimal score) { }
    record StudentResult(String studentId, String studentNo, String name, String className, Map<String, Mark> marks,
                         BigDecimal total, Integer classRank, Integer gradeRank) { }
}
