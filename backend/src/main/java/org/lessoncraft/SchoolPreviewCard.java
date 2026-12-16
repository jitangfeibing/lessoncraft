package org.lessoncraft;

import java.util.List;
import java.util.stream.Collectors;
import java.util.stream.Stream;

/** 仅供展示和复制。确认时仍读取独立的待处理草案并校验权限。 */
record SchoolPreviewCard(String draftId, String kind, String title, String status, String statusLabel,
                         List<Row> rows, List<Change> changes, String hint) {
    record Row(String label, String value) { }
    record Change(String label, String before, String after) { }

    static boolean requiresApproval(Object kind) {
        return "grade_correction".equals(kind) || "schedule_swap".equals(kind);
    }

    static SchoolPreviewCard pending(String id, String kind, String title, List<Row> rows, List<Change> changes) {
        return new SchoolPreviewCard(id, kind, title, "pending", "待确认", rows, changes,
            requiresApproval(kind) ? "提交后进入教务审批流程" : "确认后直接生效");
    }

    String markdown() {
        return "### " + title + "\n\n" + Stream.concat(
            rows.stream().map(row -> "- " + row.label() + "：" + row.value()),
            changes.stream().map(change -> "- " + change.label() + "：" + change.before() + " → " + change.after())
        ).collect(Collectors.joining("\n"));
    }
}
