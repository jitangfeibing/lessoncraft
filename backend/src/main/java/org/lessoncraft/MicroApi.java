package org.lessoncraft;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

import java.util.Map;
import java.util.UUID;

@RestController
@RequestMapping("/api/micro")
class MicroApi {
    private final SessionApi sessions;
    private final AiClient ai;

    MicroApi(SessionApi sessions, AiClient ai) {
        this.sessions = sessions;
        this.ai = ai;
    }

    @PostMapping("/decks")
    Map<String, Object> importDeck(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                   @RequestParam("file") MultipartFile file) {
        var deck = ai.upload(owner(auth) + "/decks", file);
        String original = file.getOriginalFilename();
        if (original != null && original.length() > 5) {
            String name = original.substring(0, original.length() - 5);
            deck.put("title", name.substring(0, Math.min(160, name.length())));
        }
        return deck;
    }

    @PostMapping("/decks/from-slides")
    Map<String, Object> fromSlides(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                   @RequestBody Map<String, Object> source) {
        return ai.json(owner(auth) + "/decks/from-slides", source);
    }

    @GetMapping("/decks/{id}/frames/{page}")
    ResponseEntity<StreamingResponseBody> frame(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                               @PathVariable UUID id, @PathVariable int page) {
        return ai.media(owner(auth) + "/decks/" + id + "/frames/" + page);
    }

    @PostMapping("/decks/{id}/narration")
    Map<String, Object> suggestNarration(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                         @PathVariable UUID id) {
        return ai.json(owner(auth) + "/decks/" + id + "/narration", Map.of());
    }

    @PostMapping("/decks/{id}/jobs")
    Map<String, Object> createJob(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                  @PathVariable UUID id, @RequestBody Map<String, Object> cues) {
        return ai.json(owner(auth) + "/decks/" + id + "/jobs", cues);
    }

    @GetMapping("/jobs/{id}")
    Map<String, Object> status(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                               @PathVariable UUID id) {
        return ai.json(owner(auth) + "/jobs/" + id, null);
    }

    @GetMapping("/jobs/{id}/file")
    ResponseEntity<StreamingResponseBody> video(@RequestHeader(value = "Authorization", defaultValue = "") String auth,
                                               @PathVariable UUID id) {
        return ai.media(owner(auth) + "/jobs/" + id + "/file");
    }

    private String owner(String auth) {
        return "/micro/" + sessions.user(auth).get("id");
    }
}
