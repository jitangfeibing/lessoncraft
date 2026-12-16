package org.lessoncraft;

import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;

import java.util.*;
import java.util.function.Supplier;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@Service
class SchoolTimetable {
    private static final List<String> POSITION = List.of("className", "term", "day", "period", "weekFrom", "weekTo", "parity");
    private static final List<String> LESSON = List.of("subject", "teacher", "room");
    private static final Set<String> PARITIES = Set.of("每周", "单周", "双周");
    private final RecordStore store;
    private final TransactionTemplate transactions;

    SchoolTimetable(RecordStore store, TransactionTemplate transactions) {
        this.store = store;
        this.transactions = transactions;
    }

    <T> T write(Supplier<T> work) {
        return transactions.execute(status -> {
            store.lockTimetable();
            return work.get();
        });
    }

    List<Map<String, Object>> rows() {
        var rows = store.list("timetable");
        Map<String, Set<Integer>> exclusions = new HashMap<>();
        for (var row : rows) {
            if (row.containsKey("sourceSlotId")) {
                exclusions.computeIfAbsent(text(row, "sourceSlotId"), id -> new TreeSet<>())
                    .add((Integer) row.get("weekFrom"));
            }
        }
        // 先从全校记录推导例外，再按权限筛选，避免原任课教师看到已换走的课。
        for (var row : rows) {
            var weeks = exclusions.get(text(row, "id"));
            if (weeks != null) row.put("excludedWeeks", weeks);
        }
        return rows;
    }

    Map<String, Object> save(ClassScope scope, String id, Map<String, Object> body, boolean update) {
        return write(() -> {
            List<Map<String, Object>> current = rows();
            var row = validate(scope, body);
            if (update) {
                var old = current.stream().filter(item -> id.equals(item.get("id"))).findFirst()
                    .orElseThrow(() -> problem(404, "找不到对应课次"));
                scope.checkWrite("timetable", old);
                requireRule(old);
                if (old.containsKey("excludedWeeks")) {
                    if (POSITION.stream().anyMatch(key -> !text(row, key).equals(text(old, key))))
                        throw problem(409, "该排课已有单周调整，不能改动班级、学期、节次或适用周次");
                    row.put("excludedWeeks", old.get("excludedWeeks"));
                }
            }
            checkConflict(row, current, Set.of(id));
            row.remove("excludedWeeks");
            return store.put("timetable", id, row);
        });
    }

    void delete(ClassScope scope, String id) {
        write(() -> {
            var row = scope.require("timetable", id);
            scope.checkWrite("timetable", row);
            requireRule(row);
            boolean adjusted = store.list("timetable").stream().anyMatch(item -> id.equals(item.get("sourceSlotId")));
            boolean pending = store.list("swaps").stream().anyMatch(item -> "待审核".equals(item.get("status"))
                && (id.equals(item.get("slotId")) || id.equals(item.get("targetId"))));
            if (adjusted || pending) throw problem(409, "该课次已有单周调整或待审核换课申请");
            return store.delete("timetable", id);
        });
    }

    private static void requireRule(Map<String, Object> row) {
        if (row.containsKey("sourceSlotId")) throw problem(409, "单周调整请通过换课申请处理");
    }

    Map<String, Object> validate(ClassScope scope, Map<String, Object> body) {
        Map<String, Object> row = new LinkedHashMap<>();
        for (String key : POSITION) row.put(key, required(body, key));
        for (String key : LESSON) row.put(key, required(body, key));
        row.put("day", number(body, "day", 1, 7));
        row.put("period", number(body, "period", 0, 8));
        int from = number(body, "weekFrom", 1, 30);
        row.put("weekFrom", from);
        row.put("weekTo", number(body, "weekTo", from, 30));
        if (!PARITIES.contains(row.get("parity")) || !hasWeeks(row))
            throw problem(400, "该周次范围没有符合单双周的课次");
        scope.checkWrite("timetable", row);
        return row;
    }

    static Map<String, Object> snapshot(Map<String, Object> row) {
        Map<String, Object> copy = new LinkedHashMap<>(row);
        copy.remove("excludedWeeks");
        return copy;
    }

    void apply(String swapId, int week, Map<String, Object> first, Map<String, Object> second,
               List<Map<String, Object>> rows) {
        var movedFirst = occurrence(swapId, week, first, second);
        var movedSecond = occurrence(swapId, week, second, first);
        var ignored = Set.of(text(first, "id"), text(second, "id"));
        checkConflict(movedFirst, rows, ignored);
        checkConflict(movedSecond, rows, ignored);
        saveOccurrence(first, movedFirst);
        saveOccurrence(second, movedSecond);
    }

    private void saveOccurrence(Map<String, Object> slot, Map<String, Object> occurrence) {
        String id = slot.containsKey("sourceSlotId") ? text(slot, "id") : UUID.randomUUID().toString();
        store.put("timetable", id, occurrence);
    }

    private static Map<String, Object> occurrence(String swapId, int week, Map<String, Object> slot,
                                                  Map<String, Object> lesson) {
        Map<String, Object> row = new LinkedHashMap<>(slot);
        for (String key : LESSON) row.put(key, lesson.get(key));
        row.put("weekFrom", week);
        row.put("weekTo", week);
        row.put("parity", "每周");
        row.put("sourceSlotId", slot.getOrDefault("sourceSlotId", slot.get("id")));
        row.put("swapId", swapId);
        row.remove("excludedWeeks");
        return row;
    }

    static void checkConflict(Map<String, Object> row, List<Map<String, Object>> rows, Set<String> ignored) {
        for (var other : rows) {
            if (ignored.contains(text(other, "id")) || !samePosition(row, other) || !overlap(row, other)) continue;
            if (row.get("className").equals(other.get("className"))) throw problem(409, "该周次的班级存在课次冲突");
            if (row.get("teacher").equals(other.get("teacher"))) throw problem(409, "该周次的授课教师存在课次冲突");
            if (row.get("room").equals(other.get("room"))) throw problem(409, "该周次的教室存在课次冲突");
        }
    }

    static boolean samePosition(Map<String, Object> a, Map<String, Object> b) {
        return a.get("term").equals(b.get("term")) && a.get("day").equals(b.get("day")) && a.get("period").equals(b.get("period"));
    }

    private static boolean overlap(Map<String, Object> a, Map<String, Object> b) {
        int end = Math.min((Integer) a.get("weekTo"), (Integer) b.get("weekTo"));
        for (int week = Math.max((Integer) a.get("weekFrom"), (Integer) b.get("weekFrom")); week <= end; week++) {
            if (inWeek(a, week) && inWeek(b, week)) return true;
        }
        return false;
    }

    static boolean hasWeeks(Map<String, Object> row) {
        return overlap(row, row);
    }

    static boolean inWeek(Map<String, Object> row, int week) {
        String parity = text(row, "parity");
        return week >= (Integer) row.get("weekFrom") && week <= (Integer) row.get("weekTo")
            && ("每周".equals(parity) || (week % 2 == 0 ? "双周" : "单周").equals(parity))
            && !(row.get("excludedWeeks") instanceof Collection<?> excluded && excluded.contains(week));
    }

    static String required(Map<String, Object> body, String key) {
        String value = text(body, key).strip();
        if (value.isEmpty() || value.length() > 3000) throw problem(400, "请填写有效的必填字段");
        return value;
    }

    static int number(Map<String, Object> body, String key, int min, int max) {
        try {
            int value = Integer.parseInt(text(body, key));
            if (value >= min && value <= max) return value;
        } catch (NumberFormatException ignored) { }
        throw problem(400, "数值必须是 " + min + " 到 " + max + " 之间的整数");
    }
}
