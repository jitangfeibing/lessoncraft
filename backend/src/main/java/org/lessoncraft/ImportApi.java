package org.lessoncraft;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

import java.util.*;

import static org.lessoncraft.ApiProblem.problem;

@RestController
@RequestMapping("/api/imports/{bucket}")
class ImportApi {
    private static final Map<String, List<String>> KEYS = Map.of(
        "students", List.of("studentNo", "name", "grade", "className", "gender", "status"),
        "grades", List.of("studentNo", "subject", "score", "term", "exam"),
        "timetable", List.of("className", "term", "weekFrom", "weekTo", "parity", "day", "period", "subject", "teacher", "room"),
        "fitness", List.of("studentNo", "term", "type", "graduationYear", "score", "measuredOn", "height", "weight", "vitalCapacity", "detail", "measurementStatus")
    );
    private static final Map<String, List<String>> HEADERS = Map.of(
        "students", List.of("学号", "姓名", "年级", "班级", "性别", "学籍状态"),
        "grades", List.of("学号", "学科", "成绩", "学期", "考试名称"),
        "timetable", List.of("班级", "学期", "起始周", "结束周", "单双周", "星期(1-7)", "节次(0为早自习)", "学科", "授课教师", "教室"),
        "fitness", List.of("学号", "学期", "体测类型", "毕业年份", "总分", "测试日期", "身高(cm)", "体重(kg)", "肺活量(mL)", "评语", "测试状态")
    );
    private static final Map<String, List<Object>> EXAMPLES = Map.of(
        "students", List.of("DEMO001", "示例学生", "六年级", "六年级 1 班", "男", "在读"),
        "grades", List.of("S001", "数学", 90, "2026 秋季", "期中考试"),
        "timetable", List.of("六年级 1 班", "2026 秋季", 1, 18, "单周", 2, 6, "数学", "周老师", "教学楼 201"),
        "fitness", List.of("S001", "2026 秋季", "毕业", 2026, 92, "2026-11-16", 153.5, 45, 2150, "示例记录", "已测")
    );
    private static final List<String> OLD_TIMETABLE_HEADERS =
        List.of("班级", "学期", "起始周", "结束周", "单双周", "星期(1-5)", "节次", "学科", "授课教师", "教室");
    private final SessionApi sessions;
    private final SchoolRecords records;
    private final AiClient ai;

    ImportApi(SessionApi sessions, SchoolRecords records, AiClient ai) {
        this.sessions = sessions;
        this.records = records;
        this.ai = ai;
    }

    @GetMapping("/template")
    ResponseEntity<byte[]> template(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @PathVariable String bucket) {
        sessions.user(auth);
        SchoolRecords.requireImportable(bucket);
        return ai.export("xlsx", Map.of("title", "Excel 导入模板", "headers", HEADERS.get(bucket), "rows", List.of(EXAMPLES.get(bucket))));
    }

    @PostMapping("/preview")
    Map<String, Object> preview(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                @PathVariable String bucket, @RequestParam("file") MultipartFile file) {
        ClassScope scope = sessions.scope(auth);
        SchoolRecords.requireImportable(bucket);
        Map<String, Object> parsed = ai.upload("/read-xlsx", file);
        Object headers = parsed.get("headers");
        boolean oldFitness = "fitness".equals(bucket) && HEADERS.get(bucket).subList(0, 10).equals(headers);
        if (!HEADERS.get(bucket).equals(headers) && !("timetable".equals(bucket) && OLD_TIMETABLE_HEADERS.equals(headers)) && !oldFitness)
            throw problem(422, "表头与模板不符，请保留模板的列名和顺序");
        List<Map<String, Object>> inputs = toInputs(bucket, parsed);
        SchoolRecords.Batch batch = records.preview(scope, bucket, inputs);
        return Map.of("headers", HEADERS.get(bucket), "keys", KEYS.get(bucket), "rows", inputs,
            "valid", batch.rows().size(), "errors", batch.errors(), "skipped", batch.skipped());
    }

    @PostMapping("/commit")
    Map<String, Integer> commit(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                               @PathVariable String bucket, @RequestBody List<Map<String, Object>> rows) {
        return records.commit(sessions.scope(auth), bucket, rows);
    }

    @SuppressWarnings("unchecked")
    private List<Map<String, Object>> toInputs(String bucket, Map<String, Object> parsed) {
        List<String> keys = KEYS.get(bucket);
        List<Map<String, Object>> inputs = new ArrayList<>();
        for (var row : (List<Map<String, Object>>) parsed.get("rows")) {
            List<String> cells = (List<String>) row.get("cells");
            Map<String, Object> input = new LinkedHashMap<>();
            input.put("line", row.get("line"));
            for (int i = 0; i < keys.size(); i++) input.put(keys.get(i), i < cells.size() ? cells.get(i) : "");
            inputs.add(input);
        }
        return inputs;
    }
}
