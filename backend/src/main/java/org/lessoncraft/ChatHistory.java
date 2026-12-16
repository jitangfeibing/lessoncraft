package org.lessoncraft;

import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;

import static org.lessoncraft.ApiProblem.text;

@Component
class ChatHistory {
    private static final String SCHOOL_SCOPE = "schoolScope";
    private static final String SCORE_QUERY = "scoreQuery";
    private static final String KNOWLEDGE_CONTEXT = "knowledgeContext";
    private static final String IMAGE_NAME = "imageFileName";
    private static final String REQUEST_ID = "lastRequestId";
    private static final String REPLY_INDEX = "lastReplyIndex";
    private final RecordStore store;

    ChatHistory(RecordStore store) {
        this.store = store;
    }

    List<Map<String, Object>> list(ClassScope scope) {
        Map<String, Map<String, Object>> rows = new LinkedHashMap<>();
        store.list(bucket(scope)).forEach(row -> rows.put(text(row, "id"), row));
        for (var row : store.list(legacyBucket(scope))) {
            rows.putIfAbsent(text(row, "id"), legacyChat(scope, row));
        }
        return rows.values().stream().map(row -> visible(scope, row))
            .filter(row -> !messages(row).isEmpty()).toList();
    }

    String key(ClassScope scope, String id) {
        return bucket(scope) + "/" + id;
    }

    Map<String, Object> find(ClassScope scope, String id, boolean forUpdate) {
        var current = forUpdate ? store.findForUpdate(bucket(scope), id) : store.find(bucket(scope), id);
        if (current.isPresent()) return current.get();
        var legacy = forUpdate ? store.findForUpdate(legacyBucket(scope), id) : store.find(legacyBucket(scope), id);
        return legacy.map(row -> legacyChat(scope, row)).orElse(Map.of());
    }

    void delete(ClassScope scope, String id) {
        store.delete(bucket(scope), id);
        store.delete(legacyBucket(scope), id);
        store.delete(pictureBucket(scope), id);
    }

    String image(ClassScope scope, String id, Map<String, Object> saved) {
        if (text(saved, IMAGE_NAME).isBlank()) return "";
        return store.find(pictureBucket(scope), id).map(row -> text(row, "image")).orElse("");
    }

    private String pictureBucket(ClassScope scope) {
        return bucket(scope) + ":picture";
    }

    List<Map<String, Object>> teachingMessages(Map<String, Object> saved, boolean webSearch) {
        // 资料正文每轮重新取证。历史答复保留给老师查看。
        var messages = messages(saved);
        var teaching = new ArrayList<Map<String, Object>>();
        for (int i = 0; i < messages.size(); i++) {
            var message = messages.get(i);
            boolean asksAboutKnowledge = "user".equals(message.get("role")) && i + 1 < messages.size()
                && knowledgeReply(messages.get(i + 1));
            if (!message.containsKey(SCHOOL_SCOPE) && !knowledgeReply(message) && !asksAboutKnowledge) {
                teaching.add(webSearch ? Map.of("role", message.get("role"), "content", message.get("content")) : message);
            }
        }
        return teaching;
    }

    String lastTeachingQuestion(Map<String, Object> saved) {
        var messages = messages(saved);
        if (messages.size() < 2) return "";
        var question = messages.get(messages.size() - 2);
        if (question.containsKey(SCHOOL_SCOPE) || !"user".equals(question.get("role"))
            || knowledgeReply(messages.get(messages.size() - 1))) return "";
        return shortQuestion(text(question, "content"));
    }

    Map<?, ?> scoreQuery(ClassScope scope, Map<String, Object> chat) {
        return inSchoolScope(scope, chat) && chat.get(SCORE_QUERY) instanceof Map<?, ?> query ? query : Map.of();
    }

    Object studentEdit(ClassScope scope, Map<String, Object> chat) {
        return inSchoolScope(scope, chat) ? chat.get(StudentEditDraft.KEY) : null;
    }

    Object schoolSubmission(ClassScope scope, Map<String, Object> chat) {
        return inSchoolScope(scope, chat) ? chat.get(SchoolSubmission.KEY) : null;
    }

    String replay(ClassScope scope, Map<String, Object> chat, String requestId) {
        if (requestId.isBlank() || !requestId.equals(chat.get(REQUEST_ID))) return null;
        var reply = messages(chat).get(((Number) chat.get(REPLY_INDEX)).intValue());
        if (reply.containsKey(SCHOOL_SCOPE) && !inSchoolScope(scope, reply)) {
            throw ApiProblem.problem(403, "当前账号的会话权限已变更，请重试");
        }
        return text(reply, "content");
    }

    Map<String, Object> beforeRegeneration(Map<String, Object> saved, String requestId, String prompt) {
        var messages = messages(saved);
        int end = messages.size();
        if (!requestId.equals(saved.get(REQUEST_ID)) || !saved.containsKey("regenerate") || end < 2
            || messages.get(end - 1).containsKey(SCHOOL_SCOPE) || !prompt.equals(messages.get(end - 2).get("content"))) {
            throw ApiProblem.problem(409, "会话已更新，请重新打开后再生成");
        }
        // 仅在新回答成功后覆盖原回合。资料追问仍须从原问题之前的出处出发。
        var row = new LinkedHashMap<>(saved);
        row.put("messages", messages.subList(0, end - 2));
        row.put(KNOWLEDGE_CONTEXT, saved.getOrDefault("priorKnowledgeContext", Map.of()));
        return row;
    }

    Map<String, Object> forTurn(Map<String, Object> chat, Map<String, String> selection, String requestId) {
        var row = new LinkedHashMap<>(chat);
        // 与本轮消息一起落库。确认和取消会追加消息，但不能改变重发指向的回复。
        if (requestId.isBlank()) {
            row.remove(REQUEST_ID);
            row.remove(REPLY_INDEX);
        } else {
            row.put(REQUEST_ID, requestId);
            row.put(REPLY_INDEX, messages(chat).size() + 1);
        }
        if (Objects.equals(chat.get(TeachingKnowledge.SELECTION), selection)) return row;
        row.remove(KNOWLEDGE_CONTEXT);
        if (selection == null) row.remove(TeachingKnowledge.SELECTION);
        else row.put(TeachingKnowledge.SELECTION, selection);
        return row;
    }

    Object knowledgeContext(Map<String, Object> saved) {
        return saved.getOrDefault(KNOWLEDGE_CONTEXT, Map.of());
    }

    Map<String, Object> saveTeaching(ClassScope scope, String id, Map<String, Object> saved, String prompt,
                                     Map<String, Object> data, boolean usesImage, String answer, Object sources) {
        boolean fromKnowledge = sources instanceof List<?> refs && !refs.isEmpty();
        var row = append(saved, prompt, data, answer, "", fromKnowledge, "expired");
        if (saved.containsKey(REQUEST_ID)) {
            var options = new LinkedHashMap<String, Object>();
            options.put("requestId", saved.get(REQUEST_ID));
            for (String key : List.of("modelId", "thinking", "webSearch")) {
                if (data.containsKey(key)) options.put(key, data.get(key));
            }
            if (usesImage) options.put("reuseImage", true);
            row.put("regenerate", options);
            row.put("priorKnowledgeContext", knowledgeContext(saved));
        }
        if (fromKnowledge) row.put(KNOWLEDGE_CONTEXT, Map.of("question", shortQuestion(prompt), "sources", sources));
        String image = text(data, "image");
        if (!image.isBlank()) {
            String fileName = text(data, "fileName");
            row.put(IMAGE_NAME, fileName.isBlank() ? "上次上传的图片" : fileName);
            store.put(pictureBucket(scope), id, Map.of("image", image));
        } else if (!text(data, "attachment").isBlank() && row.remove(IMAGE_NAME) != null) {
            store.delete(pictureBucket(scope), id);
        }
        return store.put(bucket(scope), id, row);
    }

    Map<String, Object> saveDecision(ClassScope scope, String id, Map<String, Object> saved, String prompt,
                                     String answer, boolean confirm) {
        var row = append(saved, prompt, Map.of(), answer, scope.storageKey("edu-chat"), false,
            confirm ? "confirmed" : "cancelled");
        return visible(scope, store.put(bucket(scope), id, row));
    }

    Map<String, Object> saveSchool(ClassScope scope, String id, Map<String, Object> saved, String prompt,
                                  String answer, SchoolChatAgent.Turn turn) {
        String scopeKey = scope.storageKey("edu-chat");
        var row = append(saved, prompt, Map.of(), answer, scopeKey, false, "expired");
        var card = turn.previewCard();
        if (card != null) messages(row).get(messages(row).size() - 1).put("previewCard", card);
        row.put(SCHOOL_SCOPE, scopeKey);
        row.put(SCORE_QUERY, turn.context());
        row.put("status", turn.status());
        if (turn.studentEdit() != null) row.put(StudentEditDraft.KEY, turn.studentEdit());
        if (turn.schoolSubmission() != null) row.put(SchoolSubmission.KEY, turn.schoolSubmission());
        return store.put(bucket(scope), id, row);
    }

    Map<String, Object> completion(Map<String, Object> row) {
        var event = new LinkedHashMap<String, Object>();
        var messages = messages(row);
        int index = row.get(REPLY_INDEX) instanceof Number n ? n.intValue() : messages.size() - 1;
        var reply = messages.get(index);
        event.put("done", true);
        event.put("school", reply.containsKey(SCHOOL_SCOPE));
        event.put("previewCard", reply.get("previewCard"));
        event.put("regenerate", row.get("regenerate"));
        event.put("status", row.get("status"));
        event.put(StudentEditDraft.KEY, row.get(StudentEditDraft.KEY));
        event.put(SchoolSubmission.KEY, row.get(SchoolSubmission.KEY));
        event.put(IMAGE_NAME, row.get(IMAGE_NAME));
        return event;
    }

    private Map<String, Object> visible(ClassScope scope, Map<String, Object> row) {
        var messages = messages(row);
        var visible = messages.stream().filter(message -> !message.containsKey(SCHOOL_SCOPE) || inSchoolScope(scope, message))
            .map(ChatHistory::withoutSchoolScope).toList();
        var result = withoutSchoolScope(row);
        result.remove("priorKnowledgeContext");
        result.remove(REQUEST_ID);
        result.remove(REPLY_INDEX);
        result.remove("status");
        result.put("messages", visible);
        result.remove(SCORE_QUERY);
        result.remove(KNOWLEDGE_CONTEXT);
        if (!inSchoolScope(scope, row)) {
            result.remove(StudentEditDraft.KEY);
            result.remove(SchoolSubmission.KEY);
        }
        if (visible.size() != messages.size()) {
            String title = visible.stream().filter(message -> "user".equals(message.get("role")))
                .findFirst().map(message -> shortTitle(text(message, "content"))).orElse("");
            result.put("title", title);
        }
        return result;
    }

    private static Map<String, Object> append(Map<String, Object> saved, String prompt, Map<String, Object> data,
                                              String answer, String schoolScope, boolean fromKnowledge,
                                              String previousStatus) {
        var messages = new ArrayList<>(messages(saved));
        if (saved.containsKey(StudentEditDraft.KEY) || saved.containsKey(SchoolSubmission.KEY)) {
            finishPreview(messages, previousStatus);
        }
        var question = new LinkedHashMap<String, Object>(Map.of("role", "user", "content", prompt, "fileName", text(data, "fileName")));
        String attachment = text(data, "attachment");
        if (!attachment.isBlank()) question.put("attachment", attachment);
        var response = new LinkedHashMap<String, Object>(Map.of("role", "assistant", "content", answer, "modelId", text(data, "modelId")));
        if (fromKnowledge) response.put("knowledgeReply", true);
        messages.add(scoped(question, schoolScope));
        messages.add(scoped(response, schoolScope));
        var row = new LinkedHashMap<>(saved);
        // 仅最新成功回合可以挂确认卡。失败或未提交的回合不改变原草案。
        row.remove("regenerate");
        row.remove("priorKnowledgeContext");
        row.remove(StudentEditDraft.KEY);
        row.remove(SchoolSubmission.KEY);
        row.put("status", "completed");
        row.put("messages", messages);
        if (text(saved, "title").isEmpty()) row.put("title", shortTitle(prompt));
        return row;
    }

    private static void finishPreview(List<Map<String, Object>> messages, String status) {
        if (messages.isEmpty()) return;
        int index = messages.size() - 1;
        var reply = messages.get(index);
        if (!(reply.get("previewCard") instanceof Map<?, ?> card) || !"pending".equals(card.get("status"))) return;
        boolean approval = SchoolPreviewCard.requiresApproval(card.get("kind"));
        String label = switch (status) {
            case "confirmed" -> approval ? "已提交 · 待审批" : "已生效";
            case "cancelled" -> "已取消";
            default -> "已过期";
        };
        var snapshot = new LinkedHashMap<Object, Object>(card);
        snapshot.put("status", status);
        snapshot.put("statusLabel", label);
        snapshot.put("hint", "");
        var updated = new LinkedHashMap<>(reply);
        updated.put("previewCard", snapshot);
        messages.set(index, updated);
    }

    private static Map<String, Object> legacyChat(ClassScope scope, Map<String, Object> row) {
        // 旧教务记录沿用原有权限版本。接续聊天时随新消息一起写入统一历史。
        String scopeKey = scope.storageKey("edu-chat");
        var copy = scoped(row, scopeKey);
        copy.put("messages", messages(row).stream().map(message -> scoped(message, scopeKey)).toList());
        return copy;
    }

    private static Map<String, Object> scoped(Map<String, Object> data, String scopeKey) {
        if (scopeKey.isEmpty()) return data;
        var copy = new LinkedHashMap<>(data);
        copy.put(SCHOOL_SCOPE, scopeKey);
        return copy;
    }

    private static Map<String, Object> withoutSchoolScope(Map<String, Object> data) {
        var copy = new LinkedHashMap<>(data);
        copy.remove(SCHOOL_SCOPE);
        return copy;
    }

    private static boolean inSchoolScope(ClassScope scope, Map<String, Object> data) {
        return scope.storageKey("edu-chat").equals(data.get(SCHOOL_SCOPE));
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> messages(Map<String, Object> row) {
        return (List<Map<String, Object>>) row.getOrDefault("messages", List.of());
    }

    private static String shortTitle(String prompt) {
        return prompt.substring(0, Math.min(28, prompt.length()));
    }

    private static String shortQuestion(String prompt) {
        return prompt.substring(0, Math.min(300, prompt.length()));
    }

    private static boolean knowledgeReply(Map<String, Object> message) {
        return Boolean.TRUE.equals(message.get("knowledgeReply"))
            || ("assistant".equals(message.get("role")) && text(message, "content").contains("\n**资料库来源**\n"));
    }

    private static String bucket(ClassScope scope) { return "chat:" + scope.actorId() + ":chat"; }

    private static String legacyBucket(ClassScope scope) { return "chat:" + scope.storageKey("edu-chat"); }
}
