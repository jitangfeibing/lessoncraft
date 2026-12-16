package org.lessoncraft;

import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.BiFunction;
import java.util.function.Supplier;

import static org.lessoncraft.ApiProblem.problem;
import static org.lessoncraft.ApiProblem.text;

@RestController
@RequestMapping("/api")
class TeachingApi {
    private static final Set<String> TASKS = Set.of("lesson", "slides", "quiz", "rubric", "essay", "micro", "illustration", "comment");
    private final Set<String> activeStreams = ConcurrentHashMap.newKeySet();
    private final RecordStore store;
    private final SessionApi sessions;
    private final AiClient ai;
    private final ChatHistory history;
    private final SchoolChatAgent schoolAgent;
    private final TeachingKnowledge knowledge;
    private final SchoolRecords records;
    private final TransactionTemplate transactions;

    TeachingApi(RecordStore store, SessionApi sessions, AiClient ai, ChatHistory history,
                SchoolChatAgent schoolAgent, TeachingKnowledge knowledge, SchoolRecords records, TransactionTemplate transactions) {
        this.store = store;
        this.sessions = sessions;
        this.ai = ai;
        this.history = history;
        this.schoolAgent = schoolAgent;
        this.knowledge = knowledge;
        this.records = records;
        this.transactions = transactions;
    }

    @GetMapping("/drafts/{kind}")
    List<Map<String, Object>> drafts(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @PathVariable String kind) {
        return store.list(draftBucket(auth, kind));
    }

    @PostMapping("/drafts/{kind}")
    Map<String, Object> saveDraft(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @PathVariable String kind, @RequestBody Map<String, Object> body) {
        String bucket = draftBucket(auth, kind);
        String id = text(body, "id");
        if (!id.isBlank()) store.require(bucket, id);
        Object data = body.getOrDefault("data", Map.of());
        String content = text(body, "content");
        if ("essay".equals(kind) && data instanceof Map<?, ?> fields && fields.containsKey("criteria")) {
            var validated = ai.json("/essay/draft", fields);
            data = validated.get("data");
            content = text(validated, "content");
        }
        if ("quiz".equals(kind) && data instanceof Map<?, ?> fields && fields.containsKey("questions")) {
            var validated = ai.json("/quiz/draft", fields);
            data = validated.get("data");
            content = text(validated, "content");
        }
        if ("illustration".equals(kind) && data instanceof Map<?, ?> fields) {
            var validated = ai.json("/illustrations/preview", fields.get("illustration"));
            content = text(body, "title");
            data = Map.of("illustration", validated.get("illustration"));
        }
        if (content.isBlank() || content.length() > 60000) throw problem(400, "请填写有效的成果内容");
        return store.put(bucket, id.isBlank() ? UUID.randomUUID().toString() : id,
            Map.of("title", text(body, "title"), "content", content, "data", data, "updatedAt", java.time.Instant.now().toString()));
    }

    @PostMapping("/generate/{kind}")
    Map<String, Object> generate(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @PathVariable String kind, @RequestBody Map<String, Object> body) {
        draftBucket(auth, kind);
        if ("lesson".equals(kind)) {
            var documents = lessonDocuments(auth, body);
            validateLesson(body, !documents.isEmpty());
            if (!documents.isEmpty()) {
                return ai.json("/generate", Map.of("kind", kind, "data", body, "knowledgeDocuments", documents));
            }
        }
        if ("quiz".equals(kind) && body.get("referenceLibrary") != null) {
            var selection = knowledge.select(auth, body.get("referenceLibrary"));
            return ai.json("/generate", Map.of("kind", kind, "data", body, "knowledgeDocuments", selection.documents()));
        }
        return ai.json("/generate", Map.of("kind", kind, "data", body));
    }

    private List<Map<String, Object>> lessonDocuments(String auth, Map<String, Object> body) {
        Object scope = body.get("knowledgeScope");
        Object ids = body.getOrDefault("knowledgeIds", List.of());
        if (!(ids instanceof List<?> list) || list.size() > 8) throw problem(400, "最多选择 8 份资料");
        if (!list.isEmpty()) {
            var documents = new ArrayList<Map<String, Object>>();
            for (Object id : list) {
                if (!(id instanceof String key) || key.isBlank()) throw problem(400, "请选择有效资料");
                documents.addAll(knowledge.select(auth, Map.of("documentId", key,
                    "scope", scope == null ? "personal" : scope)).documents());
            }
            return documents;
        }
        Object options = body.get("referenceLibrary");
        if (options == null && scope != null) options = Map.of("scope", scope);
        return options == null ? List.of() : knowledge.select(auth, options).documents();
    }

    static void validateLesson(Map<String, Object> body, boolean hasReferences) {
        Object duration = body.getOrDefault("durationMinutes", 45);
        if (!(duration instanceof Integer minutes) || minutes < 5 || minutes > 900)
            throw problem(400, "计划时长须为 5 至 900 分钟的整数");
        Object files = body.getOrDefault("attachments", List.of());
        if (!(files instanceof List<?> attachments) || attachments.size() > 8)
            throw problem(400, "最多上传 8 份教材");
        for (Object item : attachments) {
            if (!(item instanceof Map<?, ?> file) || !(file.get("name") instanceof String name)
                || name.isBlank() || name.length() > 255 || !(file.get("content") instanceof String content)
                || content.isBlank() || content.codePointCount(0, content.length()) > 18000)
                throw problem(400, "教材须有文件名及不超过 18000 字的正文");
        }
        boolean supplied = hasReferences || !attachments.isEmpty() || body.get("revision") != null;
        for (String key : List.of("prompt", "courseName", "title", "topic", "teachingContent")) {
            if (body.get(key) == null) continue;
            if (!(body.get(key) instanceof String value) || value.length() > 60000)
                throw problem(400, "请提供不超过 60000 字的教案文本");
            supplied |= !value.isBlank();
        }
        if (!supplied) throw problem(400, "请填写课题、导入教材或选择可用的资料");
    }

    @GetMapping("/chats/{kind}")
    List<Map<String, Object>> chats(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @PathVariable String kind) {
        requireChatKind(kind);
        var chats = history.list(sessions.scope(auth));
        knowledge.restoreSelections(auth, chats);
        return chats;
    }

    @PostMapping("/internal/school-agent/{tool}")
    Map<String, String> executeSchoolTool(@RequestHeader(value = "X-School-Agent-Ticket", required = false) UUID ticket,
                                          @PathVariable String tool,
                                          @RequestBody Map<String, Object> arguments) {
        return schoolAgent.executeTool(ticket, tool, arguments);
    }

    @DeleteMapping("/chats/{kind}/{id}")
    void deleteChat(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @PathVariable String kind, @PathVariable String id) {
        requireChatKind(kind);
        ClassScope scope = sessions.scope(auth);
        String key = history.key(scope, id);
        if (!activeStreams.add(key)) throw problem(409, "请先停止正在生成的回答");
        try {
            transactions.executeWithoutResult(status -> history.delete(scope, id));
        } finally {
            activeStreams.remove(key);
        }
    }

    @PostMapping("/chats/{kind}/{id}/{change:student-edit|submission}")
    Map<String, Object> decideStudentEdit(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                          @PathVariable String kind, @PathVariable String id, @PathVariable String change,
                                          @RequestBody StudentEditDecision decision) {
        requireChatKind(kind);
        ClassScope initialScope = sessions.scope(auth);
        boolean confirm = "confirm".equals(decision.action());
        if (!confirm && !"cancel".equals(decision.action())) throw problem(400, "请选择确认或取消修改");
        String key = history.key(initialScope, id);
        if (!activeStreams.add(key)) throw problem(409, "当前会话正在处理上一条消息");
        try {
            // 档案更新和会话清除待确认状态一起提交，重复确认时能识别失效的预览。
            return transactions.execute(status -> {
                ClassScope scope = currentChatScope(auth, initialScope);
                var saved = history.find(scope, id, true);
                boolean submission = "submission".equals(change);
                String answer;
                if (submission) {
                    var draft = SchoolSubmission.pending(history.schoolSubmission(scope, saved), decision.draftId());
                    if (confirm) records.save(scope, draft.bucket(), UUID.randomUUID().toString(), draft.fields(), false);
                    answer = !confirm ? "已取消本次提交。" : "students".equals(draft.bucket())
                        ? "学生档案已新增。" : draft.title() + "已提交，等待教务审核。";
                } else {
                    if (confirm) scope.requireWriteAccess("students");
                    var draft = StudentEditDraft.pending(history.studentEdit(scope, saved), decision.draftId());
                    if (confirm) records.confirmStudentEdit(scope, draft);
                    answer = confirm ? "学生档案已保存。" : "已取消本次学生档案修改。";
                }
                String prompt = (confirm ? "确认" : "取消") + (submission ? "提交" : "修改");
                var chat = history.saveDecision(scope, id, saved, prompt, answer, confirm);
                knowledge.restoreSelections(auth, List.of(chat));
                return chat;
            });
        } finally {
            activeStreams.remove(key);
        }
    }

    record StudentEditDecision(String draftId, String action) { }

    @PostMapping(value = "/chats/{kind}/{id}", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    ResponseEntity<StreamingResponseBody> chat(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @PathVariable String kind, @PathVariable String id, @RequestBody Map<String, Object> body) {
        requireChatKind(kind);
        ClassScope initialScope = sessions.scope(auth);
        if (!id.matches("[a-zA-Z0-9-]{1,64}")) throw problem(400, "会话编号无效");
        String prompt = text(body, "prompt").strip();
        if (prompt.isEmpty() || prompt.length() > 8000) throw problem(400, "请输入 1 到 8000 字的问题");
        if (text(body, "attachment").length() > 18000) throw problem(400, "附件文字不能超过 18000 字");
        if (text(body, "image").length() > 7_000_000) throw problem(413, "图片附件上限 5 MB");
        String requestId = text(body, "requestId").strip();
        if (requestId.length() > 64) throw problem(400, "请求编号过长");
        String key = history.key(initialScope, id);
        if (!activeStreams.add(key)) throw problem(409, "当前会话正在处理上一条消息");
        try {
            // 先锁定会话，再读取上下文和解释本轮问题，避免并行追问覆盖查询状态。
            var previous = history.find(initialScope, id, false);
            Supplier<ClassScope> currentScope = () -> currentChatScope(auth, initialScope);
            String replay = history.replay(initialScope, previous, requestId);
            if (replay != null) {
                return chatStream(key, out -> {
                    currentScope.get();
                    sendEvent(out, Map.of("delta", replay, "replace", true));
                    sendEvent(out, history.completion(previous));
                });
            }
            Object options = body.getOrDefault(TeachingKnowledge.SELECTION, previous.get(TeachingKnowledge.SELECTION));
            boolean webSearch = Boolean.TRUE.equals(body.get("webSearch"));
            if (options != null && webSearch) {
                throw problem(400, "请选择资料库检索或公网联网");
            }
            var selected = knowledge.select(auth, options);
            String regenerateOf = text(body, "regenerateOf");
            var context = regenerateOf.isBlank() ? previous : history.beforeRegeneration(previous, regenerateOf, prompt);
            var saved = history.forTurn(context, selected == null ? null : selected.options(), requestId);
            var data = new LinkedHashMap<>(body);
            data.remove("requestId");
            data.remove("regenerateOf");
            var reuseImage = data.remove("reuseImage");
            boolean originalImage = !regenerateOf.isBlank() && previous.get("regenerate") instanceof Map<?, ?> optionsUsed
                && Boolean.TRUE.equals(optionsUsed.get("reuseImage")) && Boolean.TRUE.equals(optionsUsed.get("webSearch"));
            if ((!webSearch || originalImage) && Boolean.TRUE.equals(reuseImage)
                && text(body, "image").isBlank() && text(body, "attachment").isBlank()) {
                var image = history.image(initialScope, id, previous);
                if (!image.isBlank()) {
                    data.put("image", image);
                    data.put("fileName", previous.get("imageFileName"));
                }
            }
            var request = new LinkedHashMap<String, Object>(Map.of("kind", "chat", "data", data,
                "history", history.teachingMessages(saved, webSearch)));
            if (selected != null) {
                request.put("knowledgeDocuments", selected.documents());
                request.put("knowledgeContext", history.knowledgeContext(saved));
            }
            return chatStream(key, out -> {
                SchoolChatAgent.Turn turn;
                try (var tools = schoolAgent.open(prompt, history.scoreQuery(initialScope, saved),
                        history.lastTeachingQuestion(saved), currentScope)) {
                    request.put("school", tools.modelContext());
                    turn = streamChat(request, tools, out,
                        (answer, sources) -> transactions.execute(status ->
                            history.saveTeaching(currentScope.get(), id, saved, prompt, body,
                                !text(data, "image").isBlank(), answer, sources)));
                }
                if (turn == null) return;
                ClassScope scope = currentScope.get();
                if (!turn.reply().report().isEmpty()) {
                    sendEvent(out, Map.of("replace", true, "delta", "", "school", true));
                    streamChat(Map.of("kind", "study-report", "data", turn.reply().report()), null, out,
                        (answer, sources) -> history.saveSchool(currentScope.get(), id, saved, prompt, answer, turn));
                } else {
                    String answer = turn.reply().answer();
                    sendEvent(out, Map.of("delta", answer, "replace", true, "school", true));
                    var row = history.saveSchool(scope, id, saved, prompt, answer, turn);
                    sendEvent(out, history.completion(row));
                }
            });
        } catch (RuntimeException ex) {
            activeStreams.remove(key);
            throw ex;
        }
    }

    private ResponseEntity<StreamingResponseBody> chatStream(String key, StreamingResponseBody stream) {
        return ResponseEntity.ok()
            .contentType(new MediaType("text", "event-stream", StandardCharsets.UTF_8))
            .header("Cache-Control", "no-cache")
            .body(out -> {
                try {
                    stream.writeTo(out);
                } catch (ApiProblem ex) {
                    sendEvent(out, Map.of("error", ex.getMessage(), "status", ex.status));
                } catch (IOException ex) {
                    sendEvent(out, Map.of("error", "AI 服务连接中断"));
                } finally {
                    activeStreams.remove(key);
                }
            });
    }

    private SchoolChatAgent.Turn streamChat(Map<String, Object> request, SchoolChatAgent.ToolTurn tools,
                                            OutputStream out, BiFunction<String, Object, Map<String, Object>> save) throws IOException {
        try (BufferedReader in = ai.streamAgent(request)) {
            StringBuilder answer = new StringBuilder();
            for (String line; (line = in.readLine()) != null; ) {
                var event = line.startsWith("data: ") ? store.decode(line.substring(6)) : null;
                if (event != null && event.containsKey("stage")) {
                    send(out, line + "\n\n");
                    continue;
                }
                // Java 已取得教务结果后，结束模型流，并用业务结果替换可能已显示的开场文字。
                SchoolChatAgent.Turn result = tools == null ? null : tools.result();
                if (result != null) return result;
                // 等待模型时也刷新下游，浏览器断开后能关闭对应的 DSH 请求。
                if (line.startsWith(":")) {
                    send(out, line + "\n\n");
                    continue;
                }
                if (event == null) continue;
                if (tools != null && Boolean.TRUE.equals(event.get("offline"))) {
                    var offline = tools.offlineAnswer();
                    if (offline != null) return offline;
                    continue;
                }
                if (event.containsKey("delta")) answer.append(event.get("delta"));
                boolean complete = Boolean.TRUE.equals(event.get("done"));
                if (complete && answer.toString().isBlank()) throw problem(502, "AI 服务没有返回内容");
                if (complete) {
                    var row = save.apply(answer.toString(), event.remove("knowledgeReferences"));
                    event.putAll(history.completion(row));
                    sendEvent(out, event);
                    return null;
                }
                send(out, line + "\n\n");
                if (event.containsKey("error")) return null;
            }
            throw problem(502, "AI 响应提前结束");
        }
    }

    private void sendEvent(OutputStream out, Map<String, Object> event) throws IOException {
        send(out, "data: " + store.encode(event) + "\n\n");
    }

    private void send(OutputStream out, String value) throws IOException {
        out.write(value.getBytes(StandardCharsets.UTF_8));
        out.flush();
    }

    @PostMapping("/extract")
    Map<String, Object> extract(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @RequestParam("file") MultipartFile file) {
        sessions.user(auth);
        return ai.extract(file);
    }

    @PostMapping("/export/{format}")
    ResponseEntity<byte[]> export(@RequestHeader(value = "Authorization", defaultValue = "") String auth, @PathVariable String format, @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        return ai.export(format, body);
    }

    @PostMapping("/quiz/export")
    ResponseEntity<byte[]> exportQuiz(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                      @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        var validated = ai.json("/quiz/draft", body);
        boolean student = Boolean.TRUE.equals(body.get("studentVersion"));
        return ai.export("docx", Map.of("title", text(body, "title") + (student ? " · 练习" : " · 教师用稿"),
            "content", text(validated, student ? "studentContent" : "content")));
    }

    @PostMapping("/illustrations/{action}")
    Map<String, Object> illustration(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                     @PathVariable String action, @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        if (!Set.of("refine", "generate", "preview").contains(action)) throw problem(404, "配图操作不存在");
        return ai.json("/illustrations/" + action, body);
    }

    @GetMapping("/illustrations/sample/{kind}")
    Map<String, Object> illustrationSample(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                           @PathVariable String kind) {
        sessions.user(auth);
        if (!Set.of("flow", "geometry", "function").contains(kind)) throw problem(404, "图型不存在");
        return ai.json("/illustrations/sample/" + kind, null);
    }

    private String draftBucket(String auth, String kind) {
        if (!TASKS.contains(kind)) throw problem(404, "任务不存在");
        if ("comment".equals(kind)) return "draft:" + sessions.scope(auth).storageKey(kind);
        return "draft:" + sessions.user(auth).get("id") + ":" + kind;
    }

    private void requireChatKind(String kind) {
        if (!Set.of("chat", "edu-chat").contains(kind)) throw problem(404, "对话类型不存在");
    }

    private ClassScope currentChatScope(String auth, ClassScope initialScope) {
        ClassScope scope = sessions.scope(auth);
        if (!initialScope.storageKey("edu-chat").equals(scope.storageKey("edu-chat"))) {
            throw problem(403, "当前账号的会话权限已变更，请重试");
        }
        return scope;
    }

}
