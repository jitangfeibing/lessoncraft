package org.lessoncraft;

import jakarta.servlet.MultipartConfigElement;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.boot.web.servlet.ServletRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.web.context.WebApplicationContext;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.ContentDisposition;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.servlet.DispatcherServlet;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.*;

import static org.lessoncraft.ApiProblem.problem;

@RestController
@RequestMapping("/api/quiz")
class QuizBankApi {
    private final SessionApi sessions;
    private final AiClient ai;
    private final QuizBankStore bank;
    private final QuizAssembler assembler;
    private final RestClient renderer;

    QuizBankApi(SessionApi sessions, AiClient ai, QuizBankStore bank, QuizAssembler assembler,
                @Value("${lessoncraft.ai-url}") String aiUrl) {
        this.sessions = sessions;
        this.ai = ai;
        this.bank = bank;
        this.assembler = assembler;
        this.renderer = RestClient.create(aiUrl);
    }

    private static final int PAPER_LIMIT = 15 * 1024 * 1024;

    // multipart 上限按 Servlet 生效。仅为参考卷放宽限制，其他上传沿用全局 10 MB。
    @Bean
    static ServletRegistrationBean<DispatcherServlet> paperUploadServlet(WebApplicationContext context) {
        var servlet = new DispatcherServlet();
        servlet.setApplicationContext(context);
        var registration = new ServletRegistrationBean<>(servlet, "/api/quiz/from-paper");
        registration.setName("quizPaperUpload");
        registration.setMultipartConfig(new MultipartConfigElement("", PAPER_LIMIT, PAPER_LIMIT + 1024 * 1024, 0));
        return registration;
    }

    @PostMapping("/from-paper")
    Map<String, Object> fromPaper(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                   @RequestParam("file") List<MultipartFile> files,
                                   @RequestParam(defaultValue = "bank_first") String strategy,
                                   @RequestParam(defaultValue = "") String subject,
                                   @RequestParam(defaultValue = "") String grade,
                                   @RequestParam(defaultValue = "") String paperTitle,
                                   @RequestParam(defaultValue = "false") boolean enrichMissing) {
        sessions.user(auth);
        if (!Set.of("bank_first", "variant_all").contains(strategy)) throw problem(400, "仿出策略无效");
        if (files.size() != 1) throw problem(400, "请上传一份参考试卷");
        var file = files.get(0);
        if (file.getSize() > PAPER_LIMIT) throw problem(413, "参考试卷不能超过 15 MB");
        String name = Objects.toString(file.getOriginalFilename(), "");
        if (!name.toLowerCase(Locale.ROOT).endsWith(".docx")) throw problem(415, "请上传 .docx 参考试卷");
        String query = subject.isBlank() ? "" : "?subject=" + URLEncoder.encode(subject.strip(), StandardCharsets.UTF_8);
        var source = ai.upload("/quiz/parse-paper" + query, file);
        // AiClient 转发时会将文件名改为 file.docx。
        if ("file".equals(source.get("paperTitle"))) {
            source.put("paperTitle", name.substring(0, name.length() - 5));
        }
        return assembler.fromPaper(source, strategy, grade, paperTitle, enrichMissing);
    }

    @PostMapping("/assemble")
    Map<String, Object> assemble(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                 @RequestBody QuizAssembler.Blueprint blueprint) {
        sessions.user(auth);
        return assembler.assemble(blueprint);
    }

    @PostMapping("/bank/swap")
    Map<String, Object> swap(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                             @RequestBody QuizAssembler.Swap request) {
        sessions.user(auth);
        return Map.of("items", assembler.swap(request));
    }

    @PostMapping("/variant")
    Map<String, Object> variant(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        return ai.json("/quiz/variant", body);
    }

    @PostMapping("/enrich")
    Map<String, Object> enrich(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                               @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        return ai.json("/quiz/enrich", body);
    }

    record PaperExport(Map<String, Object> paper, Boolean studentVersion, Boolean includeStemInTeacher) {
        PaperExport {
            if (studentVersion == null) studentVersion = true;
            if (includeStemInTeacher == null) includeStemInTeacher = true;
        }
    }

    @PostMapping("/paper/export")
    void exportPaper(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                     @RequestBody PaperExport request, HttpServletResponse response) {
        sessions.user(auth);
        if (request.paper == null) throw problem(400, "请提供试卷");
        String title = ApiProblem.text(request.paper, "title").replaceAll("[\\p{Cntrl}\\\\/:*?\"<>|]", "").strip();
        String name = (title.isBlank() ? "试卷" : title) + (request.studentVersion ? "（学生版）" : "（教师答案解析版）");
        var header = ContentDisposition.attachment().filename(name + ".docx", StandardCharsets.UTF_8).build();
        try {
            renderer.post().uri("/quiz/render-docx").contentType(MediaType.APPLICATION_JSON).body(request)
                .exchange((req, upstream) -> {
                    if (!upstream.getStatusCode().is2xxSuccessful())
                        throw problem(upstream.getStatusCode().value(), "请检查试卷题目、分组与配图");
                    response.setContentType("application/vnd.openxmlformats-officedocument.wordprocessingml.document");
                    response.setHeader("Content-Disposition", header.toString());
                    upstream.getBody().transferTo(response.getOutputStream());
                    return null;
                });
        } catch (RestClientException ex) {
            throw problem(502, "无法连接试卷导出服务");
        }
    }

    @GetMapping("/media/images/{asset}")
    ResponseEntity<StreamingResponseBody> image(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                                @PathVariable String asset) {
        sessions.user(auth);
        if (!asset.matches("[A-Za-z0-9._-]+\\.(png|jpg|jpeg|webp)")) throw problem(400, "配图名称无效");
        return ai.media("/quiz/media/images/" + asset);
    }

    @PostMapping("/media/upload")
    Map<String, Object> upload(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                               @RequestParam MultipartFile file) {
        sessions.user(auth);
        return ai.upload("/quiz/media/upload", file);
    }

    @GetMapping("/bank/facets")
    Map<String, Object> facets(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                               @RequestParam(defaultValue = "") String subject,
                               @RequestParam(defaultValue = "") String grade) {
        sessions.user(auth);
        return bank.facets(subject.strip(), grade.strip());
    }

    @GetMapping("/bank/questions")
    Map<String, Object> questions(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                  @RequestParam(defaultValue = "") String subject,
                                  @RequestParam(defaultValue = "") String grade,
                                  @RequestParam(defaultValue = "") String paperCategory,
                                  @RequestParam(defaultValue = "") String questionType,
                                  @RequestParam(defaultValue = "") String difficulty,
                                  @RequestParam(defaultValue = "") List<String> tags,
                                  @RequestParam(defaultValue = "") String keyword,
                                  @RequestParam(defaultValue = "20") int limit,
                                  @RequestParam(defaultValue = "0") int offset) {
        sessions.user(auth);
        if (limit < 1 || limit > 100 || offset < 0) throw problem(400, "每页题量应为 1 至 100，偏移量不能为负");
        var points = tags.stream().map(String::strip).filter(s -> !s.isEmpty()).distinct().toList();
        return bank.search(subject.strip(), grade.strip(), paperCategory.strip(), questionType.strip(),
            difficulty.strip(), points, keyword.strip(), limit, offset);
    }

    record Batch(List<Map<String, Object>> items) {}

    @PostMapping("/bank/import")
    Map<String, Integer> importQuestions(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                         @RequestBody Batch batch) {
        var role = sessions.user(auth).get("role");
        if (!"教师".equals(role) && !"管理员".equals(role)) throw problem(403, "仅教师或管理员可以导入题目");
        if (batch.items() == null || batch.items().isEmpty()) throw problem(400, "请提供待导入的题目");
        int index = 0;
        for (var item : batch.items()) {
            index++;
            String error = invalidField(item);
            if (error != null) throw problem(400, "第 " + index + " 题字段缺失或无效：" + error);
        }
        return bank.upsertBatch(batch.items());
    }

    private static final Map<String, Integer> LENGTHS = Map.of("fingerprint", 64, "subject", 40, "grade", 40,
        "paperCategory", 40, "paperTitle", 255, "type", 24, "difficulty", 24);

    private String invalidField(Map<String, Object> item) {
        if (item == null) return "item";
        for (var entry : LENGTHS.entrySet()) {
            if (!(item.get(entry.getKey()) instanceof String s) || s.isBlank() || s.length() > entry.getValue())
                return entry.getKey();
        }
        if (!QuizAssembler.TYPES.containsKey(item.get("type"))) return "type";
        if (!(item.get("stem") instanceof String stem) || stem.isBlank()) return "stem";
        if (!(item.get("score") instanceof Integer score) || score < 1) return "score";
        if (!(item.get("needsExplanation") instanceof Boolean needs)) return "needsExplanation";
        if (!needs && (!(item.get("explanation") instanceof String s) || s.isBlank())) return "explanation";
        if (!(item.get("knowledgePoints") instanceof List<?> tags)
            || tags.stream().anyMatch(t -> !(t instanceof String s) || s.isBlank() || s.length() > 100))
            return "knowledgePoints";
        if ("composite".equals(item.get("type"))) {
            if (!(item.get("subQuestions") instanceof List<?> parts) || parts.isEmpty()) return "subQuestions";
            long total = 0;
            for (Object value : parts) {
                if (!(value instanceof Map<?, ?> part) || !(part.get("type") instanceof String type)
                    || !QuizAssembler.TYPES.containsKey(type) || type.equals("composite") || type.equals("essay")
                    || !(part.get("stem") instanceof String s) || s.isBlank()
                    || !(part.get("score") instanceof Integer points) || points < 1
                    || invalidAnswer(part) != null) return "subQuestions";
                total += points;
            }
            if (total != score) return "subQuestions.score";
        }
        return invalidAnswer(item);
    }

    private String invalidAnswer(Map<?, ?> item) {
        if (!(item.get("answers") instanceof List<?> answers) || answers.isEmpty()
            || answers.stream().anyMatch(a -> !(a instanceof String s) || s.isBlank())) return "answers";
        if (Set.of("single", "multiple").contains(item.get("type"))) {
            if (!(item.get("options") instanceof List<?> options) || options.size() < 2
                || options.stream().anyMatch(o -> !(o instanceof String s) || s.isBlank())) return "options";
            int min = "single".equals(item.get("type")) ? 1 : 2;
            if (answers.size() < min || (min == 1 && answers.size() != 1) || new HashSet<>(answers).size() != answers.size()
                || answers.stream().anyMatch(a -> !((String) a).matches("[A-F]") || ((String) a).charAt(0) - 'A' >= options.size()))
                return "answers";
        } else if ("judge".equals(item.get("type")) && (answers.size() != 1 || !Set.of("正确", "错误").contains(answers.get(0)))) {
            return "answers";
        }
        return null;
    }
}
