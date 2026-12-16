package org.lessoncraft;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

import java.util.Map;

import static org.lessoncraft.ApiProblem.problem;

@RestController
@RequestMapping("/api/slides")
class SlideApi {
    private final SessionApi sessions;
    private final AiClient ai;

    SlideApi(SessionApi sessions, AiClient ai) {
        this.sessions = sessions;
        this.ai = ai;
    }

    @GetMapping("/templates")
    Map<String, Object> templates(@RequestHeader(value = "Authorization", defaultValue = "") String auth) {
        sessions.user(auth);
        return ai.json("/slides/templates", null);
    }

    @GetMapping("/templates/{id}/file")
    ResponseEntity<byte[]> templateFile(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                        @PathVariable String id) {
        sessions.user(auth);
        if (!id.matches("[a-z0-9-]+")) throw problem(404, "原模板不存在");
        return ai.slideTemplate(id);
    }

    @PostMapping("/preview")
    Map<String, Object> preview(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                @RequestBody Map<String, Object> draft) {
        sessions.user(auth);
        return ai.json("/slides/preview", draft);
    }

    @PostMapping("/plan")
    Map<String, Object> plan(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                             @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        return ai.json("/slides/plan", body);
    }

    @PostMapping("/chat-outline")
    Map<String, Object> chatOutline(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                    @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        return ai.json("/slides/chat-outline", body);
    }

    @PostMapping("/chat-edit")
    Map<String, Object> chatEdit(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                 @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        return ai.json("/slides/chat-edit", body);
    }

    @PostMapping("/patch-text")
    Map<String, Object> patchText(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                  @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        return ai.json("/slides/patch-text", body);
    }

    @PostMapping("/generate-deck")
    Map<String, Object> generateDeck(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                     @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        return ai.json("/slides/generate-deck", body);
    }

    @PostMapping("/generate-jobs")
    Map<String, Object> createGenerationJob(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                             @RequestBody Map<String, Object> body) {
        var owner = sessions.user(auth).get("id").toString();
        return ai.slideJob("/slides/generate-jobs", body, owner);
    }

    @GetMapping("/generate-jobs/{jobId}")
    Map<String, Object> generationJob(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                      @PathVariable String jobId) {
        var owner = sessions.user(auth).get("id").toString();
        if (!jobId.matches("[a-f0-9]{12,32}")) throw problem(404, "课件生成任务不存在");
        return ai.slideJob("/slides/generate-jobs/" + jobId, null, owner);
    }

    @PostMapping("/retry-page")
    Map<String, Object> retryPage(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                  @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        return ai.json("/slides/retry-page", body);
    }

    @PostMapping("/revise")
    Map<String, Object> revise(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                               @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        return ai.json("/slides/revise", body);
    }

    @PostMapping("/image")
    Map<String, Object> image(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                              @RequestBody Map<String, Object> body) {
        sessions.user(auth);
        return ai.json("/slides/image", body);
    }

    @PostMapping("/upload-image")
    Map<String, Object> uploadImage(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                    @RequestParam("file") MultipartFile file) {
        sessions.user(auth);
        return ai.upload("/slides/upload-image", file);
    }

    @GetMapping("/assets/{asset}")
    ResponseEntity<StreamingResponseBody> asset(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                                @PathVariable String asset) {
        sessions.user(auth);
        if (!asset.matches("[a-zA-Z0-9_-]{4,64}\\.(png|jpg|jpeg|webp)")) {
            throw problem(404, "配图资源不存在");
        }
        return ai.media("/slides/assets/" + asset);
    }
}
