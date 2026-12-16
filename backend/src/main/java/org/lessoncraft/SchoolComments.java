package org.lessoncraft;

import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.*;

import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.time.format.DateTimeParseException;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@RestController
@RequestMapping("/api")
class SchoolComments {
    static final String TERMS = "comment-terms";
    private final SessionApi sessions;
    private final RecordStore store;
    private final TransactionTemplate transactions;
    private final AiClient ai;

    SchoolComments(SessionApi sessions, RecordStore store, TransactionTemplate transactions, AiClient ai) {
        this.sessions = sessions;
        this.store = store;
        this.transactions = transactions;
        this.ai = ai;
    }

    @GetMapping("/comments/terms")
    List<Map<String, Object>> terms(@RequestHeader(value = "Authorization", defaultValue = "") String auth) {
        sessions.user(auth);
        return store.list(TERMS);
    }

    @PostMapping("/comments/terms")
    Map<String, Object> saveTerm(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                 @RequestBody Map<String, Object> body) {
        sessions.admin(auth);
        String term = text(body, "term").strip();
        if (term.isEmpty() || term.length() > 64) throw problem(400, "请填写有效的学期名称");
        LocalDate start = date(text(body, "startDate"));
        LocalDate end = date(text(body, "endDate"));
        if (end.isBefore(start)) throw problem(400, "学期结束日期不能早于开始日期");
        return store.put(TERMS, term, Map.of("term", term, "startDate", start.toString(), "endDate", end.toString()));
    }

    @GetMapping("/comments/evidence")
    Evidence preview(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                     @RequestParam("studentId") String studentId, @RequestParam("term") String term) {
        return evidence(sessions.scope(auth), studentId.strip(), term.strip());
    }

    @PostMapping("/generate/comment")
    Map<String, Object> generate(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                 @RequestBody Map<String, Object> body) {
        var captured = evidence(sessions.scope(auth), text(body, "studentId").strip(), text(body, "term").strip());
        String checkedVersion = text(body, "evidenceVersion");
        if (!checkedVersion.isEmpty() && !checkedVersion.equals(captured.version()))
            throw problem(409, "评语依据已变化，请重新核对本学期记录");
        String notes = text(body, "notes").strip();
        if (notes.length() > 3000) throw problem(400, "教师补充观察最多 3000 字");
        if (notes.isEmpty() && captured.records().values().stream().allMatch(List::isEmpty))
            throw problem(400, "本学期暂无可用记录，请填写教师观察或手写评语");
        return ai.json("/generate", Map.of("kind", "comment", "data", Map.of(
            "term", captured.term(), "notes", notes, "records", captured.records()
        )));
    }

    private Evidence evidence(ClassScope scope, String studentId, String term) {
        if (studentId.isEmpty() || term.isEmpty()) throw problem(400, "请选择学期和学生");
        return transactions.execute(status -> {
            scope.require("students", studentId);
            var savedTerm = store.find(TERMS, term).orElseThrow(() -> problem(400, "请先由管理员设置该学期的起止日期"));
            LocalDate start = date(text(savedTerm, "startDate"));
            LocalDate end = date(text(savedTerm, "endDate"));
            Map<String, List<Map<String, Object>>> records = new LinkedHashMap<>();
            records.put("grades", scope.studentRows("grades", studentId, term).stream()
                .map(row -> fields(row, "exam", "subject", "score", "maxScore", "absent")).toList());
            records.put("awards", scope.studentRows("awards", studentId, "").stream()
                .filter(row -> within(row, start, end)).map(row -> fields(row, "type", "level", "date", "detail")).toList());
            records.put("behavior", scope.studentRows("behavior", studentId, "").stream()
                .filter(row -> within(row, start, end)).map(row -> fields(row, "type", "date", "detail")).toList());
            String data = store.encode(List.of(studentId, term, start.toString(), end.toString(), records));
            String version = UUID.nameUUIDFromBytes(data.getBytes(StandardCharsets.UTF_8)).toString();
            return new Evidence(term, start.toString(), end.toString(), records, version);
        });
    }

    private static boolean within(Map<String, Object> row, LocalDate start, LocalDate end) {
        try {
            LocalDate recorded = LocalDate.parse(text(row, "date"));
            return !recorded.isBefore(start) && !recorded.isAfter(end);
        } catch (DateTimeParseException ignored) {
            return false;
        }
    }

    private static Map<String, Object> fields(Map<String, Object> row, String... keys) {
        Map<String, Object> result = new LinkedHashMap<>();
        for (String key : keys) if (row.get(key) != null) result.put(key, row.get(key));
        return result;
    }

    private static LocalDate date(String value) {
        try { return LocalDate.parse(value); }
        catch (DateTimeParseException ignored) { throw problem(400, "请填写有效的学期起止日期"); }
    }

    record Evidence(String term, String startDate, String endDate, Map<String, List<Map<String, Object>>> records, String version) { }
}
