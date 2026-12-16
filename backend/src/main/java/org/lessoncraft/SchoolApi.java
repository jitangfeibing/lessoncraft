package org.lessoncraft;

import org.springframework.web.bind.annotation.*;

import java.util.*;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@RestController
@RequestMapping("/api/records")
class SchoolApi {
    private final RecordStore store;
    private final SessionApi sessions;
    private final Accounts accounts;
    private final SchoolRecords records;
    private final SchoolClasses classes;
    private final SchoolExams exams;
    private final ExamResults examResults;
    private final SchoolStudents students;

    SchoolApi(RecordStore store, SessionApi sessions, Accounts accounts, SchoolRecords records, SchoolClasses classes,
              SchoolExams exams, ExamResults examResults, SchoolStudents students) {
        this.store = store;
        this.sessions = sessions;
        this.accounts = accounts;
        this.records = records;
        this.classes = classes;
        this.exams = exams;
        this.examResults = examResults;
        this.students = students;
    }

    @GetMapping("/classes")
    List<SchoolClasses.SchoolClass> listClasses(@RequestHeader(value = "Authorization", defaultValue = "") String auth) {
        return classes.list(sessions.scope(auth));
    }

    @PostMapping("/classes")
    SchoolClasses.SchoolClass createClass(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                         @RequestBody Map<String, Object> body) {
        sessions.admin(auth);
        return classes.create(body);
    }

    @GetMapping("/exams")
    List<SchoolExams.Exam> listExams(@RequestHeader(value = "Authorization", defaultValue = "") String auth) {
        return exams.visible(sessions.scope(auth));
    }

    @GetMapping("/exams/{id}/summary")
    ExamResults.Summary examSummary(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                    @PathVariable String id) {
        return examResults.summary(sessions.scope(auth), id);
    }

    @PostMapping("/exams")
    SchoolExams.Exam createExam(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                @RequestBody SchoolExams.Draft body) {
        sessions.admin(auth);
        return exams.create(body);
    }

    @PostMapping("/exams/{id}/publish")
    SchoolExams.Publication publishExam(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                       @PathVariable String id) {
        return exams.publish(id, sessions.scope(auth));
    }

    @GetMapping("/home")
    Map<String, Long> home(@RequestHeader(value = "Authorization", defaultValue = "") String auth) {
        return records.home(sessions.scope(auth));
    }

    @GetMapping("/students/{id}/detail")
    SchoolStudents.Detail studentDetail(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @PathVariable String id) {
        return students.detail(sessions.scope(auth), id);
    }

    @PostMapping("/students/{id}/transfer")
    Map<String, Object> transferStudent(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                        @PathVariable String id, @RequestBody Map<String, Object> body) {
        return records.transferStudent(sessions.scope(auth), id, body);
    }

    @GetMapping("/{bucket}")
    List<Map<String, Object>> list(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @PathVariable String bucket) {
        if ("accounts".equals(bucket)) {
            sessions.admin(auth);
            return store.list(bucket).stream().map(accounts::publicView).toList();
        }
        return records.list(sessions.scope(auth), bucket);
    }

    @PostMapping("/{bucket}")
    Map<String, Object> create(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                               @PathVariable String bucket, @RequestBody Map<String, Object> body) {
        return save(auth, bucket, UUID.randomUUID().toString(), body, false);
    }

    @PutMapping("/{bucket}/{id}")
    Map<String, Object> update(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                               @PathVariable String bucket, @PathVariable String id, @RequestBody Map<String, Object> body) {
        return save(auth, bucket, id, body, true);
    }

    private Map<String, Object> save(String auth, String bucket, String id, Map<String, Object> body, boolean update) {
        if ("accounts".equals(bucket)) {
            sessions.admin(auth);
            return accounts.save(id, body, update);
        }
        return records.save(sessions.scope(auth), bucket, id, body, update);
    }

    @DeleteMapping("/{bucket}/{id}")
    void delete(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @PathVariable String bucket, @PathVariable String id) {
        if ("accounts".equals(bucket)) {
            var user = sessions.user(auth);
            if (!"管理员".equals(user.get("role"))) throw problem(403, "需要管理员权限");
            if ("admin".equals(id) || id.equals(user.get("id"))) throw problem(409, "无法删除初始管理员或当前账号");
            if (!store.delete(bucket, id)) throw problem(404, "账号不存在");
            return;
        }
        records.delete(sessions.scope(auth), bucket, id);
    }

    @PostMapping("/{bucket}/{id}/review")
    Map<String, Object> review(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                               @PathVariable String bucket, @PathVariable String id, @RequestBody Map<String, Object> body) {
        return records.review(sessions.scope(auth), bucket, id, text(body, "decision"));
    }
}
