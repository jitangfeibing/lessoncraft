package org.lessoncraft;

import com.fasterxml.jackson.annotation.JsonIgnore;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import static org.lessoncraft.ApiProblem.problem;

record SchoolSubmission(String id, String bucket, String title, Map<String, Object> fields,
                        @JsonIgnore SchoolPreviewCard previewCard) {
    static final String KEY = "schoolSubmission";
    private static final Set<String> BUCKETS = Set.of("students", "corrections", "swaps");

    SchoolSubmission {
        if (!BUCKETS.contains(bucket)) throw problem(409, "这项草案已失效，请重新发起");
    }

    static SchoolSubmission prepare(String bucket, String kind, String title, Map<String, Object> fields,
                                    List<SchoolPreviewCard.Row> rows, List<SchoolPreviewCard.Change> changes) {
        String id = UUID.randomUUID().toString();
        return new SchoolSubmission(id, bucket, title, fields, SchoolPreviewCard.pending(id, kind, title, rows, changes));
    }

    @SuppressWarnings("unchecked")
    static SchoolSubmission pending(Object value, String id) {
        if (!(value instanceof Map<?, ?> draft) || id == null || !id.equals(draft.get("id")))
            throw problem(409, "这份申请预览已失效，请重新发起");
        return new SchoolSubmission(id, (String) draft.get("bucket"), (String) draft.get("title"),
            (Map<String, Object>) draft.get("fields"), null);
    }
}
