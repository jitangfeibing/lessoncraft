package org.lessoncraft;

import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;
import java.util.function.UnaryOperator;
import java.util.stream.Collectors;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@RestController
@RequestMapping("/api/knowledge/documents")
class TeachingKnowledge {
    static final String SELECTION = "knowledge";
    private static final String PERSONAL = "personal";
    private static final String SCHOOL = "school";
    private static final String SCHOOL_BUCKET = "knowledge:school:shared";
    private static final List<String> METADATA = List.of("publisher", "version", "stage", "subject");
    private final SessionApi sessions;
    private final RecordStore store;
    private final AiClient ai;
    private final TransactionTemplate transactions;

    TeachingKnowledge(SessionApi sessions, RecordStore store, AiClient ai, TransactionTemplate transactions) {
        this.sessions = sessions;
        this.store = store;
        this.ai = ai;
        this.transactions = transactions;
    }

    @GetMapping
    List<Map<String, Object>> list(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                   @RequestParam(defaultValue = PERSONAL) String scope) {
        var account = sessions.user(auth);
        boolean school = schoolScope(scope);
        boolean managesSchool = school && "管理员".equals(account.get("role"));
        return store.list(bucket(account, school)).stream()
            .filter(document -> managesSchool || readable(document, school))
            .map(TeachingKnowledge::metadata).toList();
    }

    @PostMapping
    Map<String, Object> upload(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                               @RequestParam(defaultValue = PERSONAL) String scope,
                               @RequestParam("file") MultipartFile file, @RequestParam Map<String, String> fields) {
        boolean school = schoolScope(scope);
        if (school) sessions.admin(auth);
        String bucket = school ? SCHOOL_BUCKET : bucket(sessions.user(auth), false);
        var document = extract(file, fields);
        if (school) publish(document);
        return metadata(store.put(bucket, UUID.randomUUID().toString(), document));
    }

    @PostMapping("/{id}/replace")
    Map<String, Object> replace(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                               @PathVariable String id, @RequestParam("file") MultipartFile file,
                               @RequestParam Map<String, String> fields) {
        sessions.admin(auth);
        var document = extract(file, fields);
        publish(document);
        return updateShared(auth, id, previous -> document);
    }

    @PatchMapping("/{id}/publication")
    Map<String, Object> publication(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                   @PathVariable String id, @RequestBody Publication request) {
        if (request.published() == null) throw problem(400, "请选择发布或下架");
        return updateShared(auth, id, document -> {
            document.put("published", request.published());
            return document;
        });
    }

    record Publication(Boolean published) { }

    private Map<String, Object> updateShared(String auth, String id,
                                             UnaryOperator<Map<String, Object>> update) {
        sessions.admin(auth);
        return transactions.execute(status -> {
            var document = store.findForUpdate(SCHOOL_BUCKET, id)
                .orElseThrow(() -> problem(404, "找不到共享资料"));
            return metadata(store.put(SCHOOL_BUCKET, id, update.apply(document)));
        });
    }

    private static void publish(Map<String, Object> document) {
        document.put("scope", SCHOOL);
        document.put("published", true);
        // 替换内容后，旧出处的章节位置需要重新查证。
        document.put("revision", UUID.randomUUID().toString());
    }

    private Map<String, Object> extract(MultipartFile file, Map<String, String> fields) {
        Map<String, Object> document = new LinkedHashMap<>();
        String fileName = Objects.toString(file.getOriginalFilename(), "").replace('\\', '/');
        document.put("fileName", field(fileName.substring(fileName.lastIndexOf('/') + 1)));
        for (String name : METADATA) document.put(name, field(fields.get(name)));
        document.put("content", text(ai.extract(file), "content"));
        return document;
    }

    @DeleteMapping("/{id}")
    void delete(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @PathVariable String id) {
        if (!store.delete(bucket(sessions.user(auth), false), id)) throw problem(404, "找不到资料");
    }

    record Selection(Map<String, String> options, List<Map<String, Object>> documents) { }

    Selection select(String auth, Object options) {
        if (options == null) return null;
        if (!(options instanceof Map<?, ?> supplied)) throw problem(400, "资料库筛选须为对象");
        boolean school = schoolScope(supplied.get("scope"));
        Map<String, String> filters = new LinkedHashMap<>();
        for (String name : List.of("documentId", "version", "stage", "subject")) {
            Object value = supplied.get(name);
            if (value == null) continue;
            if (!(value instanceof String query)) throw problem(400, "资料库筛选值须为文本");
            String filter = field(query);
            if (!filter.isBlank()) filters.put(name, filter);
        }
        String bucket = bucket(sessions.user(auth), school);
        String id = filters.remove("documentId");
        var documents = id == null ? store.list(bucket) : List.of(store.find(bucket, id)
            .filter(document -> readable(document, school))
            .orElseThrow(() -> problem(404, school
                ? "共享资料已下架或不可访问，请重新选择"
                : "资料已删除或不可访问，请重新选择")));
        var allowed = documents.stream().filter(doc -> readable(doc, school) && filters.entrySet().stream()
            .allMatch(filter -> filter.getValue().equalsIgnoreCase(text(doc, filter.getKey())))).toList();
        var selection = new LinkedHashMap<>(filters);
        if (school) selection.put("scope", SCHOOL);
        if (id != null) selection.put("documentId", id);
        selection.put("label", id == null ? (school ? "学校共享资料" : "全部资料") : text(documents.get(0), "fileName"));
        return new Selection(selection, allowed);
    }

    void restoreSelections(String auth, List<Map<String, Object>> chats) {
        if (chats.stream().noneMatch(chat -> chat.containsKey(SELECTION))) return;
        var account = sessions.user(auth);
        Map<Boolean, Map<String, String>> labels = new HashMap<>();
        for (var chat : chats) {
            if (!(chat.get(SELECTION) instanceof Map<?, ?> selection)) continue;
            String id = Objects.toString(selection.get("documentId"), "");
            if (id.isEmpty()) continue;
            boolean school = schoolScope(selection.get("scope"));
            var available = labels.computeIfAbsent(school, shared -> store.list(bucket(account, shared)).stream()
                .filter(document -> readable(document, shared))
                .collect(Collectors.toMap(doc -> text(doc, "id"), doc -> text(doc, "fileName"))));
            if (!available.containsKey(id)) {
                chat.remove(SELECTION);
                chat.put("knowledgeUnavailable", true);
            } else {
                var restored = new LinkedHashMap<Object, Object>(selection);
                restored.put("label", available.get(id));
                chat.put(SELECTION, restored);
            }
        }
    }

    private static boolean schoolScope(Object scope) {
        if (scope == null || PERSONAL.equals(scope)) return false;
        if (SCHOOL.equals(scope)) return true;
        throw problem(400, "请选择个人资料或学校共享资料");
    }

    private static boolean readable(Map<String, Object> document, boolean school) {
        return !school || Boolean.TRUE.equals(document.get("published"));
    }

    private static String bucket(Map<String, Object> account, boolean school) {
        return school ? SCHOOL_BUCKET : "knowledge:" + text(account, "id");
    }

    private static Map<String, Object> metadata(Map<String, Object> document) {
        var result = new LinkedHashMap<>(document);
        result.remove("content");
        result.remove("revision");
        return result;
    }

    private static String field(String value) {
        String text = Objects.toString(value, "").strip();
        if (text.length() > 180) throw problem(400, "资料名称和描述字段不能超过 180 字");
        return text;
    }
}
