package org.lessoncraft;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@Service
class GradeCorrections {
    private final RecordStore store;
    private final SchoolExams exams;

    GradeCorrections(RecordStore store, SchoolExams exams) {
        this.store = store;
        this.exams = exams;
    }

    @Transactional
    public Map<String, Object> submit(ClassScope scope, String id, Map<String, Object> body) {
        String gradeId = requireGradeId(body);
        Map<String, Object> grade = store.findForUpdate("grades", gradeId).orElseThrow(() -> problem(404, "找不到成绩"));
        var request = checkedRequest(scope, body, grade);
        if (body.containsKey("expectedRevision") && !text(body, "expectedRevision").equals(text(request, "originalRevision")))
            throw problem(409, "原成绩已变化，请重新预览后提交");
        return store.put("corrections", id, request);
    }

    Map<String, Object> preview(ClassScope scope, Map<String, Object> body) {
        var grade = store.require("grades", requireGradeId(body));
        return checkedRequest(scope, body, grade);
    }

    private static String requireGradeId(Map<String, Object> body) {
        String gradeId = text(body, "gradeId").strip();
        String detail = text(body, "detail").strip();
        if (gradeId.isEmpty() || detail.isEmpty() || detail.length() > 3000)
            throw problem(400, "请选择成绩并填写更正理由");
        return gradeId;
    }

    private Map<String, Object> checkedRequest(ClassScope scope, Map<String, Object> body, Map<String, Object> grade) {
        String gradeId = text(grade, "id");
        String detail = text(body, "detail").strip();
        scope.checkWrite("corrections", Map.of("gradeId", gradeId));
        String examId = text(grade, "examId");
        if (!examId.isEmpty() && !exams.published(examId))
            throw problem(409, "考试尚未发布，请在成绩管理直接录改");

        boolean absent = Boolean.TRUE.equals(body.get("absent"));
        if (absent && !grade.containsKey("examSubjectId")) throw problem(400, "此成绩只支持更正分数");
        String input = text(body, "score").strip();
        Object score;
        if (grade.get("maxScore") instanceof Number max) {
            if (absent && !input.isEmpty()) throw problem(400, "更正为缺考时请留空分数");
            score = absent ? null : SchoolExams.score(input, new BigDecimal(max.toString()));
        } else {
            if (absent || !input.matches("[0-9]{1,3}") || Integer.parseInt(input) > 100)
                throw problem(400, "此成绩的更正分数须为 0 到 100 的整数");
            score = Integer.parseInt(input);
        }

        Map<String, Object> request = new LinkedHashMap<>();
        request.put("gradeId", gradeId);
        request.put("detail", detail);
        request.put("score", score);
        request.put("absent", absent);
        request.put("originalScore", grade.get("score"));
        request.put("originalAbsent", Boolean.TRUE.equals(grade.get("absent")));
        request.put("originalRevision", revision(grade));
        request.put("applicantId", scope.actorId());
        request.put("applicantName", scope.actorName());
        request.put("submittedAt", Instant.now().toString());
        request.put("status", "待审核");
        return request;
    }

    @Transactional
    public Map<String, Object> review(ClassScope scope, String id, String decision) {
        var request = store.findForUpdate("corrections", id).orElseThrow(() -> problem(404, "申请不存在"));
        if (!"待审核".equals(request.get("status"))) throw problem(409, "该申请已经处理");
        if ("已通过".equals(decision)) {
            String gradeId = text(request, "gradeId");
            var grade = store.findForUpdate("grades", gradeId).orElse(null);
            if (grade == null || !(request.get("originalRevision") instanceof Number originalRevision)
                || originalRevision.longValue() != revision(grade)) {
                decision = "已过期";
                request.put("reviewNote", "原成绩已变化、已移除或缺少原始版本。请核对后重新申请");
            } else {
                apply(gradeId, grade, request);
            }
        }
        request.put("status", decision);
        request.put("reviewerId", scope.actorId());
        request.put("reviewerName", scope.actorName());
        request.put("reviewedAt", Instant.now().toString());
        return store.put("corrections", id, request);
    }

    private void apply(String gradeId, Map<String, Object> grade, Map<String, Object> request) {
        Object score = request.get("score");
        grade.put("score", score);
        if (grade.containsKey("examSubjectId")) grade.put("absent", Boolean.TRUE.equals(request.get("absent")));
        grade.put("revision", revision(grade) + 1);
        store.put("grades", gradeId, grade);
        if (grade.get("remedialId") instanceof String remedialId) {
            var result = store.require("remedial", remedialId);
            result.put("score", score);
            if (!result.containsKey("originalGradeId"))
                result.put("outcome", SchoolRemedials.legacyOutcome(((Number) score).intValue()));
            store.put("remedial", remedialId, result);
        }
    }

    static long revision(Map<String, Object> grade) {
        return grade.get("revision") instanceof Number value ? value.longValue() : 0;
    }
}
