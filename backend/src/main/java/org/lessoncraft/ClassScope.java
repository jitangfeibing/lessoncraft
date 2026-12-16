package org.lessoncraft;

import java.util.*;
import java.util.function.Function;
import java.util.stream.Collectors;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

final class ClassScope {
    private final RecordStore store;
    private final Map<String, Object> account;
    private final String role;
    private final Map<String, SchoolClasses.SchoolClass> classes;
    private final Set<String> legacyClasses;
    private final Map<String, Set<String>> teaching = new HashMap<>();
    private final Map<String, Map<String, Map<String, Object>>> references = new HashMap<>();

    ClassScope(RecordStore store, Map<String, Object> account, Map<String, SchoolClasses.SchoolClass> classes) {
        this.store = store;
        this.account = account;
        this.role = text(account, "role");
        this.classes = classes;
        this.legacyClasses = "教师".equals(role) ? Accounts.classNames(text(account, "classNames")) : Set.of();
        if (Set.of("教师", "班主任").contains(role)) {
            for (var assignment : Accounts.teachingAssignments(account))
                teaching.computeIfAbsent(assignment.classId(), ignored -> new HashSet<>()).add(assignment.subject());
        }
    }

    boolean admin() { return "管理员".equals(role); }

    String actorId() { return text(account, "id"); }

    String actorName() { return text(account, "name"); }

    boolean schoolWide() { return admin() || Set.of("校长", "副校长").contains(role); }

    boolean readsWholeGrade(String grade) {
        return schoolWide() || ("级长".equals(role) && grade.equals(account.get("managedGrade")));
    }

    boolean canMaintainRoster() { return admin() || "班主任".equals(role); }

    boolean allowsClass(String className) {
        var classroom = classes.get(className);
        return fullClass(className) || (classroom != null && (teaching.containsKey(classroom.id()) || legacyClasses.contains(className)));
    }

    boolean readsCourse(String className, String subject) {
        return fullClass(className) || teaches(className, subject);
    }

    private boolean fullClass(String className) {
        var classroom = classes.get(className);
        return schoolWide() || (classroom != null && (homeroom(className) || readsWholeGrade(classroom.grade())));
    }

    private boolean homeroom(String className) {
        var classroom = classes.get(className);
        return "班主任".equals(role) && classroom != null && classroom.id().equals(account.get("homeroomClassId"));
    }

    private boolean teaches(String className, String subject) {
        var classroom = classes.get(className);
        return classroom != null && teaching.getOrDefault(classroom.id(), Set.of()).contains(subject);
    }

    List<Map<String, Object>> list(String bucket) {
        return filter(bucket, store.list(bucket));
    }

    List<Map<String, Object>> filter(String bucket, List<Map<String, Object>> rows) {
        return rows.stream().filter(row -> allowed(bucket, row)).toList();
    }

    List<Map<String, Object>> studentRows(String bucket, String id, String term) {
        return filter(bucket, store.studentRows(bucket, id, term));
    }

    Map<String, Object> require(String bucket, String id) {
        Map<String, Object> row = store.require(bucket, id);
        check(bucket, row);
        return row;
    }

    void check(String bucket, Map<String, Object> row) {
        if (!allowed(bucket, row)) throw problem(403, "该记录超出当前账号的班级范围或科目权限");
    }

    void requireWriteAccess(String bucket) {
        if (admin()) return;
        boolean homeroom = "班主任".equals(role);
        boolean allowed = switch (bucket) {
            case "grades", "corrections", "remedial" -> !teaching.isEmpty();
            case "timetable", "swaps" -> homeroom || !teaching.isEmpty();
            case "students", "awards", "behavior", "fitness" -> homeroom;
            default -> false;
        };
        if (!allowed) throw problem(403, "当前账号没有该模块的录入或修改权限");
    }

    void checkWrite(String bucket, Map<String, Object> row) {
        requireWriteAccess(bucket);
        if (admin()) return;
        boolean allowed = switch (bucket) {
            case "students" -> homeroom(text(row, "className"));
            case "awards", "behavior", "fitness" -> homeroom(studentClass(row));
            case "grades", "remedial" -> teaches(studentClass(row), text(row, "subject"));
            case "corrections" -> {
                var grade = reference("grades", row, "gradeId");
                yield teaches(studentClass(grade), text(grade, "subject"));
            }
            default -> allowed(bucket, row);
        };
        if (!allowed) throw problem(403, "该记录不在当前账号的可操作班级或科目范围内");
    }

    String storageKey(String kind) {
        return text(account, "id") + (admin() ? "" : ":v2:" + text(account, "scopeVersion")) + ":" + kind;
    }

    private boolean allowed(String bucket, Map<String, Object> row) {
        if (schoolWide()) return true;
        return switch (bucket) {
            case "students" -> allowsClass(text(row, "className"));
            case "timetable" -> readsCourse(text(row, "className"), text(row, "subject"));
            case "grades", "remedial" -> readsCourse(studentClass(row), text(row, "subject"));
            case "awards", "behavior", "fitness", "student-transfers" -> fullClass(studentClass(row));
            case "corrections" -> allowed("grades", reference("grades", row, "gradeId"));
            case "swaps" -> readsSwapSlot(row, "slotBefore", "slotId") && readsSwapSlot(row, "targetBefore", "targetId");
            default -> false;
        };
    }

    private boolean readsSwapSlot(Map<String, Object> row, String snapshot, String ref) {
        if (row.get(snapshot) instanceof Map<?, ?> slot)
            return readsCourse(Objects.toString(slot.get("className"), ""), Objects.toString(slot.get("subject"), ""));
        return allowed("timetable", reference("timetable", row, ref));
    }

    private String studentClass(Map<String, Object> row) {
        return text(reference("students", row, "studentId"), "className");
    }

    private Map<String, Object> reference(String bucket, Map<String, Object> row, String field) {
        Map<String, Map<String, Object>> index = references.computeIfAbsent(bucket, key -> store.list(key).stream()
            .collect(Collectors.toMap(item -> text(item, "id"), Function.identity())));
        return index.getOrDefault(text(row, field), Map.of());
    }
}
