package org.lessoncraft;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.lessoncraft.SchoolPreviewCard.Row;
import org.lessoncraft.SchoolPreviewCard.Change;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

record StudentEditDraft(String id, String studentId, Map<String, String> before, Map<String, String> changes) {
    static final String KEY = "studentEdit";
    private static final List<Field> FIELDS = List.of(
        new Field("newName", "name", "姓名"), new Field("newStudentNo", "studentNo", "学号"),
        new Field("newGender", "gender", "性别"), new Field("newStatus", "status", "学籍状态"));
    static final List<String> ARGUMENTS = FIELDS.stream().map(Field::argument).toList();

    static Map<String, String> requestedChanges(Map<String, String> query) {
        Map<String, String> changes = new LinkedHashMap<>();
        for (var field : FIELDS) {
            if (query.containsKey(field.argument())) changes.put(field.key(), query.get(field.argument()));
        }
        return changes;
    }

    static StudentEditDraft create(Map<String, Object> student, Map<String, Object> validated, Map<String, String> requested) {
        var before = SchoolRecords.studentSnapshot(student);
        Map<String, String> changes = new LinkedHashMap<>();
        for (String key : requested.keySet()) {
            String value = text(validated, key);
            if (!value.equals(before.get(key))) changes.put(key, value);
        }
        return new StudentEditDraft(UUID.randomUUID().toString(), text(student, "id"), before, changes);
    }

    @SuppressWarnings("unchecked")
    static StudentEditDraft pending(Object value, String draftId) {
        if (!(value instanceof Map<?, ?> draft) || draftId == null || !draftId.equals(draft.get("id")))
            throw problem(409, "这份修改预览已失效，请重新发起修改");
        return new StudentEditDraft(draftId, (String) draft.get("studentId"),
            (Map<String, String>) draft.get("before"), (Map<String, String>) draft.get("changes"));
    }

    SchoolPreviewCard previewCard() {
        var differences = FIELDS.stream().filter(field -> changes.containsKey(field.key()))
            .map(field -> new Change(field.label(), before.get(field.key()), changes.get(field.key()))).toList();
        return SchoolPreviewCard.pending(id, "student_edit", "学生档案修改", List.of(
            new Row("学生", before.get("name")), new Row("学号", before.get("studentNo")),
            new Row("班级", before.get("className"))), differences);
    }

    private record Field(String argument, String key, String label) { }
}
