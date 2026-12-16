package org.lessoncraft;

import org.springframework.stereotype.Service;

import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;
import static org.lessoncraft.SchoolTimetable.inWeek;
import static org.lessoncraft.SchoolTimetable.snapshot;

@Service
class SchoolSwaps {
    private final RecordStore store;
    private final SchoolTimetable timetable;

    SchoolSwaps(RecordStore store, SchoolTimetable timetable) {
        this.store = store;
        this.timetable = timetable;
    }

    Map<String, Object> submit(ClassScope scope, String id, Map<String, Object> body) {
        return timetable.write(() -> {
            var request = preview(scope, body);
            if (body.containsKey("expectedSlots") && !expectedSlots(request).equals(body.get("expectedSlots")))
                throw problem(409, "课次已变化，请重新预览后提交");
            return store.put("swaps", id, request);
        });
    }

    Map<String, Object> preview(ClassScope scope, Map<String, Object> body) {
        int week = SchoolTimetable.number(body, "week", 1, 30);
        String from = SchoolTimetable.required(body, "slotId");
        String to = SchoolTimetable.required(body, "targetId");
        String detail = SchoolTimetable.required(body, "detail");
        var rows = timetable.rows();
        var first = activeSlot(rows, from, week);
        var second = activeSlot(rows, to, week);
        if (first == null || second == null) throw problem(400, "请选择该周实际安排的两个课次");
        scope.check("timetable", first);
        scope.check("timetable", second);
        if (from.equals(to) || SchoolTimetable.samePosition(first, second))
            throw problem(400, "请选择不同节次的两节课");
        if (!first.get("className").equals(second.get("className")) || !first.get("term").equals(second.get("term")))
            throw problem(400, "换课须选择同班、同学期的两节课");
        boolean duplicate = store.list("swaps").stream().anyMatch(request -> "待审核".equals(request.get("status"))
            && Integer.valueOf(week).equals(request.get("week")) && samePair(request, from, to));
        if (duplicate) throw problem(409, "这两个课次在该周已有待审核申请");
        Map<String, Object> request = new LinkedHashMap<>();
        request.put("week", week);
        request.put("slotId", from);
        request.put("targetId", to);
        request.put("slotBefore", snapshot(first));
        request.put("targetBefore", snapshot(second));
        request.put("detail", detail);
        request.put("status", "待审核");
        request.put("applicantId", scope.actorId());
        request.put("applicantName", scope.actorName());
        request.put("submittedAt", Instant.now().toString());
        return request;
    }

    static List<?> expectedSlots(Map<String, Object> request) {
        return List.of(request.get("slotBefore"), request.get("targetBefore"));
    }

    Map<String, Object> review(ClassScope scope, String id, String decision) {
        return timetable.write(() -> {
            var request = store.require("swaps", id);
            if (!"待审核".equals(request.get("status"))) throw problem(409, "该申请已经处理");
            if ("已通过".equals(decision)) {
                if (!(request.get("week") instanceof Integer week))
                    return finish(scope, id, request, "已过期", "旧申请未指定周次，请按实际周次重新提交");
                var rows = timetable.rows();
                var first = activeSlot(rows, text(request, "slotId"), week);
                var second = activeSlot(rows, text(request, "targetId"), week);
                if (first == null || second == null || !snapshot(first).equals(request.get("slotBefore"))
                    || !snapshot(second).equals(request.get("targetBefore")))
                    return finish(scope, id, request, "已过期", "该周课次已变化，请刷新课表后重新申请");
                timetable.apply(id, week, first, second, rows);
            }
            return finish(scope, id, request, decision, "");
        });
    }

    private Map<String, Object> finish(ClassScope scope, String id, Map<String, Object> request, String decision, String note) {
        request.put("status", decision);
        request.put("reviewerId", scope.actorId());
        request.put("reviewerName", scope.actorName());
        request.put("reviewedAt", Instant.now().toString());
        if (!note.isEmpty()) request.put("reviewNote", note);
        return store.put("swaps", id, request);
    }

    private static Map<String, Object> activeSlot(List<Map<String, Object>> rows, String id, int week) {
        return rows.stream().filter(row -> id.equals(row.get("id")) && inWeek(row, week)).findFirst().orElse(null);
    }

    private static boolean samePair(Map<String, Object> row, String from, String to) {
        return (from.equals(row.get("slotId")) && to.equals(row.get("targetId")))
            || (to.equals(row.get("slotId")) && from.equals(row.get("targetId")));
    }
}
